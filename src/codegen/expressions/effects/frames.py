"""Emission of cloned effect continuations."""

from llvmlite import ir

from src.analyzer.types import COMPLEX, NONE, STRING, FunctionType
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue


class EffectAbort(Exception):
    def __init__(self, value):
        self.value = value


class EffectFrameCodegenMixin:
    def _effect_frame_type(self, fields) -> ir.Type:
        """Name a frame layout, because LLVM text repeats a literal struct at every field access."""
        names = self.__dict__.setdefault("_effect_frame_types", {})
        key = tuple(fields)
        frame = names.get(key)
        if frame is None:
            frame = names[key] = self.module.context.get_identified_type(f"sigil.frame.{len(names)}")
            frame.set_body(*key)
        return frame

    def _effect_outcome_type(self, return_type):
        return ir.LiteralStructType(
            (ir.IntType(8), self._result_payload_llvm_type(return_type), ir.IntType(8).as_pointer())
        )

    def _emit_done_effect_handle(self, node):
        result_type = self._node_semantic_type(node)
        step = self._emit_expression(node.children[0])
        if step.type != self._effect_outcome_type(result_type):
            return None
        done = self._builder.function.append_basic_block("effect_done")
        invalid = self._builder.function.append_basic_block("effect_not_done")
        tag = self._builder.extract_value(step, 0)
        self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)), done, invalid)
        self._builder.position_at_end(invalid)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(done)
        return self._builder.extract_value(step, 1, name="effect_done_value")

    def _emit_effect_frame_callback(self, frame_type, fields, name: str, *, retain: bool):
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=name)
        function.linkage = "private"
        previous_builder = self._builder
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        try:
            payload = self._builder.bitcast(function.args[0], frame_type.as_pointer())
            for index, (_, semantic_type) in enumerate(fields):
                slot = self._builder.gep(
                    payload, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                value = self._builder.load(slot)
                if self._type_ops_contains_complex(semantic_type):
                    if retain:
                        if semantic_type == COMPLEX:
                            present = self._builder.function.append_basic_block("complex_frame_copy")
                            done = self._builder.function.append_basic_block("complex_frame_copy_done")
                            self._builder.cbranch(
                                self._builder.icmp_unsigned("!=", value, ir.Constant(value.type, None)), present, done
                            )
                            self._builder.position_at_end(present)
                            self._builder.store(self._acquire_value(value, semantic_type), slot)
                            self._builder.branch(done)
                            self._builder.position_at_end(done)
                        else:
                            self._builder.store(self._acquire_value(value, semantic_type), slot)
                    else:
                        self._release_typeops_value(value, semantic_type)
                elif retain:
                    self._retain_managed(value, semantic_type)
                else:
                    self._release_managed(value, semantic_type)
            self._builder.ret_void()
        finally:
            self._builder = previous_builder
        return function

    def _emit_effect_heap_frame(self, frame: dict):
        if not frame:
            return None
        fields = tuple(frame.values())
        frame_type = self._effect_frame_type(value.type for value, _ in fields)
        source = self._entry_alloca(frame_type, "effect.frame.source")
        for index, (value, _) in enumerate(fields):
            slot = self._builder.gep(
                source, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            self._builder.store(value, slot)
        pointer = ir.IntType(8).as_pointer()
        callback_type = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
        retain = release = ir.Constant(callback_type, None)
        if any(
            self._managed_runtime(semantic_type, "retain") is not None
            or self._managed_value_needs_traversal(semantic_type)
            or self._type_ops_contains_complex(semantic_type)
            for _, semantic_type in fields
        ):
            name = f".sigil.effect.frame.{len(self.module.globals)}"
            retain = self._emit_effect_frame_callback(frame_type, fields, f"{name}.retain", retain=True)
            release = self._emit_effect_frame_callback(frame_type, fields, f"{name}.release", retain=False)
        runtime = self.module.globals.get("sigil_effect_frame_new") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(64), callback_type, callback_type)),
            name="sigil_effect_frame_new",
        )
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(frame_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
            ir.IntType(64),
        )
        payload = self._builder.call(runtime, (self._builder.bitcast(source, pointer), size, retain, release))
        return payload, frame_type

    def _release_effect_heap_frame(self, heap_frame) -> None:
        if heap_frame is None:
            return
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        self._builder.call(runtime, (heap_frame[0],))

    def _make_effect_continuation(self, node, source, expression, perform, frame, binding, suffix, cleanup):
        heap_frame = self._emit_effect_heap_frame(frame)
        resume_function = self._emit_effect_resume_function(
            node, expression, perform, frame, binding, suffix, cleanup, heap_frame
        )
        return heap_frame, resume_function

    def _emit_effect_resume_function(self, node, expression, perform, frame, binding, suffix, cleanup, heap_frame):
        template = (
            expression.type == ASTType.STRING_TEMPLATE
            and binding is not None
            and not cleanup
            and self._node_semantic_type(node) == STRING
            and all(
                child.type == ASTType.STRING_LITERAL
                or child.type == ASTType.IDENTIFIER
                and (child.value in frame or child.value == binding.value.name)
                for child in expression.children
            )
        )
        conditional = (
            expression.type == ASTType.TERNARY_EXPRESSION
            and expression.children[0] is perform
            and binding is None
            and not suffix
            and not cleanup
            and all(self._handle_computation_is_pure(branch) for branch in expression.children[1:])
        )
        if cleanup or any(
            statement.type != ASTType.CALL_EXPRESSION
            or statement.value != "print"
            or not self._handle_computation_is_pure(statement)
            or any(
                argument.type not in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL, ASTType.STRING_LITERAL}
                and not (
                    argument.type == ASTType.IDENTIFIER
                    and (argument.value in frame or binding is not None and argument.value == binding.value.name)
                )
                for argument in statement.children
            )
            for statement in suffix
        ):
            return None
        if not template and not conditional and expression is not perform:
            if expression.type != ASTType.BINARY_EXPRESSION:
                return None
            left, right = expression.children
            if not (
                binding is None
                and left is perform
                or binding is not None
                and left.type == ASTType.IDENTIFIER
                and left.value == binding.value.name
            ):
                return None
            if (
                right.type != ASTType.INTEGER_LITERAL
                and not (right.type == ASTType.IDENTIFIER and right.value in frame)
                and not (
                    right.type == ASTType.CALL_EXPRESSION
                    and right.value == "len"
                    and len(right.children) == 1
                    and right.children[0].type == ASTType.IDENTIFIER
                    and right.children[0].value in frame
                    and self._handle_computation_is_pure(right)
                )
            ):
                return None
        result_type = self._llvm_type(self._node_semantic_type(node))
        operation_type = self._llvm_type(self._node_semantic_type(perform))
        direct_managed = (
            expression is perform
            and self._supported_managed_effect_type(self._node_semantic_type(node))
            and self._node_semantic_type(node) == self._node_semantic_type(perform)
        )
        if (not isinstance(operation_type, ir.IntType) and not direct_managed) or (
            not template and not isinstance(result_type, ir.IntType) and not direct_managed
        ):
            return None
        if expression is perform and result_type != operation_type:
            return None
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(
            self.module,
            ir.FunctionType(result_type, (pointer, operation_type)),
            name=f".sigil.effect.resume.{len(self.module.globals)}",
        )
        function.linkage = "private"
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        try:
            callback_frame = (function.args[0], heap_frame[1]) if heap_frame is not None else None
            result = self._emit_resumed_branch(
                expression, perform, function.args[1], frame, binding, suffix, cleanup, node, heap_frame=callback_frame
            )
            self._builder.ret(result)
        finally:
            self._builder = previous_builder
            self._locals = previous_locals
            self._local_semantic_types = previous_types
        return function

    def _emit_effect_resume(
        self, resume_value, node, expression, perform, frame, binding, suffix, cleanup, heap_frame, resume_function
    ):
        operation_type = self._node_semantic_type(perform)
        value = self._emit_expression(resume_value, operation_type)
        value = self._coerce_option_payload(value, operation_type, source_type=self._node_semantic_type(resume_value))
        if resume_function is not None:
            if self._supported_managed_effect_type(operation_type) and self._effect_value_is_borrowed(resume_value):
                self._retain_managed(value, operation_type)
            frame_pointer = heap_frame[0] if heap_frame is not None else ir.Constant(ir.IntType(8).as_pointer(), None)
            return self._builder.call(resume_function, (frame_pointer, value))
        return self._emit_resumed_branch(
            expression,
            perform,
            value,
            frame,
            binding,
            suffix,
            cleanup,
            node,
            borrowed=self._effect_value_is_borrowed(resume_value),
            heap_frame=heap_frame,
        )

    def _emit_resumed_branch(
        self,
        expression: ASTNode,
        perform: ASTNode,
        value,
        frame: dict,
        binding,
        suffix,
        cleanup,
        handler,
        borrowed=False,
        heap_frame=None,
    ):
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        previous_perform = getattr(self, "_active_effect_node", None)
        previous_value = getattr(self, "_active_effect_value", None)
        previous_handler = getattr(self, "_active_effect_handler", None)
        previous_outer = getattr(self, "_active_outer_effect_handler", None)
        self._locals = dict(previous_locals)
        self._local_semantic_types = dict(previous_types)
        try:
            cloned = None
            if heap_frame is not None:
                pointer = ir.IntType(8).as_pointer()
                runtime = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
                    self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
                )
                cloned = self._builder.call(runtime, (heap_frame[0],), name="effect_frame_clone")
                fields = self._builder.bitcast(cloned, heap_frame[1].as_pointer())
            for index, (name, (captured, semantic_type)) in enumerate(frame.items()):
                if cloned is None:
                    self._retain_managed(captured, semantic_type)
                    slot = self._entry_alloca(captured.type, f"{name}.effect.clone")
                    self._builder.store(captured, slot)
                else:
                    slot = self._builder.gep(
                        fields, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                    )
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
            self._active_effect_node = perform
            self._active_effect_value = value
            self._active_effect_handler = handler
            self._active_outer_effect_handler = previous_handler
            if binding is not None:
                semantic_type = self._analysis["node_types"][id(binding)]
                if not isinstance(
                    self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType)
                ) and not self._supported_managed_effect_type(semantic_type):
                    raise self._error("Continuation lowering requires a scalar, string, or list suspended binding")
                if self._supported_managed_effect_type(semantic_type) and borrowed:
                    self._retain_managed(value, semantic_type)
                slot = self._entry_alloca(value.type, f"{binding.value.name}.effect.resume")
                self._builder.store(value, slot)
                self._locals[binding.value.name] = slot
                self._local_semantic_types[binding.value.name] = semantic_type
            suffix_locals = []

            def release_branch():
                self._emit_effect_cleanup(cleanup)
                for name, semantic_type in reversed(suffix_locals):
                    self._release_managed(self._builder.load(self._locals[name]), semantic_type)
                if binding is not None and self._supported_managed_effect_type(
                    self._analysis["node_types"][id(binding)]
                ):
                    self._release_managed(
                        self._builder.load(self._locals[binding.value.name]), self._analysis["node_types"][id(binding)]
                    )
                if cloned is None:
                    for name, (_, semantic_type) in reversed(tuple(frame.items())):
                        self._release_managed(self._builder.load(self._locals[name]), semantic_type)
                else:
                    self._release_effect_heap_frame((cloned, heap_frame[1]))

            for index, statement in enumerate(suffix):
                if (
                    statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    and statement.children[0].type == ASTType.PERFORM_EXPRESSION
                ):
                    remainder = suffix[index:]
                    declared = {
                        item.value.name
                        for item in remainder
                        if item.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    }
                    captures = sorted(
                        {
                            child.value
                            for child in self._nodes([*remainder, expression])
                            if child.type == ASTType.IDENTIFIER
                            and child.value in self._locals
                            and child.value not in declared
                        }
                    )
                    capture_types = tuple(self._local_semantic_types[name] for name in captures)
                    continuation = ASTNode(
                        ASTType.FUNCTION_DECLARATION,
                        ASTFunctionDeclaration(
                            ".sigil.effect.continuation", [ASTTypeValue(name, None) for name in captures], None
                        ),
                        [*remainder, ASTNode(ASTType.RETURN_STATEMENT, children=[expression])],
                        metadata={
                            "cps_signature": FunctionType(
                                "continuation", capture_types, self._node_semantic_type(handler)
                            )
                        },
                    )
                    arguments = [ASTNode(ASTType.IDENTIFIER, name) for name in captures]
                    for argument, semantic_type in zip(arguments, capture_types, strict=True):
                        self._synthetic_node_types[self._keep_synthetic_node(argument)] = semantic_type  # type: ignore[attr-defined]
                    call = ASTNode(ASTType.CALL_EXPRESSION, continuation.value.name, arguments)
                    nested = ASTNode(ASTType.HANDLE_EXPRESSION, children=[call, *handler.children[1:]])
                    self._synthetic_node_types[self._keep_synthetic_node(nested)] = self._node_semantic_type(handler)  # type: ignore[attr-defined]
                    try:
                        result = self._emit_suspended_function_handle(nested, continuation)
                    except EffectAbort:
                        release_branch()
                        raise
                    break
                if (
                    statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    and statement.children[0].type == ASTType.IDENTIFIER
                    and (
                        statement.children[0].value in frame
                        or any(statement.children[0].value == name for name, _ in suffix_locals)
                        or (binding is not None and statement.children[0].value == binding.value.name)
                    )
                    and (
                        isinstance(
                            self._llvm_type(self._node_semantic_type(statement.children[0])),
                            (ir.IntType, ir.FloatType, ir.DoubleType),
                        )
                        or self._supported_managed_effect_type(self._node_semantic_type(statement.children[0]))
                    )
                    and self._handle_computation_is_pure(statement.children[1])
                ):
                    self._emit_assignment(statement)
                elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    semantic_type = self._analysis["node_types"][id(statement)]
                    initial = statement.children[0]
                    managed = self._supported_managed_effect_type(semantic_type)
                    if not self._handle_computation_is_pure(initial) or (
                        not managed
                        and not isinstance(self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType))
                    ):
                        raise self._error("Continuation lowering does not support this suffix declaration")
                    initial_value = self._emit_expression(initial, semantic_type)
                    if managed and self._effect_value_is_borrowed(initial):
                        self._retain_managed(initial_value, semantic_type)
                    slot = self._entry_alloca(initial_value.type, f"{statement.value.name}.effect.suffix")
                    self._builder.store(initial_value, slot)
                    self._locals[statement.value.name] = slot
                    self._local_semantic_types[statement.value.name] = semantic_type
                    suffix_locals.append((statement.value.name, semantic_type))
                elif statement.type == ASTType.CALL_EXPRESSION and self._handle_computation_is_pure(statement):
                    self._emit_effect_discarded(statement)  # type: ignore[attr-defined]
                elif statement.type == ASTType.PERFORM_EXPRESSION and self._node_semantic_type(statement) == NONE:
                    self._emit_expression(statement)
                elif self._effect_builtin_statement_is_pure(statement):  # type: ignore[attr-defined]
                    self._emit_effect_discarded(statement)  # type: ignore[attr-defined]
                else:
                    raise self._error("Continuation lowering does not support this suffix statement")
            else:
                result = (
                    ir.Constant(ir.IntType(8), 0)
                    if expression.type == ASTType.NONE_LITERAL
                    else self._emit_expression(expression)
                )
                if expression.type == ASTType.IDENTIFIER and (
                    expression.value in frame
                    or binding is not None
                    and expression.value == binding.value.name
                    or any(expression.value == name for name, _ in suffix_locals)
                ):
                    self._retain_managed(result, self._node_semantic_type(expression))
                if (
                    expression is perform
                    and borrowed
                    and binding is None
                    and self._supported_managed_effect_type(self._node_semantic_type(expression))
                ):
                    self._retain_managed(result, self._node_semantic_type(expression))
            release_branch()
            return result
        finally:
            self._active_effect_node = previous_perform
            self._active_effect_value = previous_value
            self._active_effect_handler = previous_handler
            self._active_outer_effect_handler = previous_outer
            self._locals = previous_locals
            self._local_semantic_types = previous_types
