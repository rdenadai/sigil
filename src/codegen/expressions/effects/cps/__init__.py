"""Runtime dispatch for tagged effectful Callable results."""

from dataclasses import replace

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import INT32
from src.codegen.expressions.effects.worklist import CLONE, RELEASE
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue
from src.codegen.ffi import compiler_c_function

from .arguments import CPSArgumentBindingsMixin
from .classes import ClassCPSCodegenMixin
from .clauses import ClauseCPSCodegenMixin
from .dispatch import DispatchCPSCodegenMixin
from .handlers import HandlerSignatureCPSCodegenMixin


class RuntimeCPSCodegenMixin(
    CPSArgumentBindingsMixin,
    ClassCPSCodegenMixin,
    ClauseCPSCodegenMixin,
    DispatchCPSCodegenMixin,
    HandlerSignatureCPSCodegenMixin,
):
    def _runtime_cps_may_suspend(self, computation):
        signature = self._runtime_cps_signature(computation)
        if signature is None:
            return True
        if computation.type == ASTType.CLASS_MEMBER_ACCESS:
            return True
        callable_type = self._callable_function_type(signature)
        for function in self.module.functions:
            if function.linkage == "private" or function.function_type != callable_type:
                continue
            if function.name in self._decorated_function_slots:
                return True
            if not function.blocks or "sigil_effect_frame_new" in str(function) or ".effect.loop." in str(function):
                return True
            for source in self._ast.get("body", ()):
                if source.type != ASTType.FUNCTION_DECLARATION:
                    continue
                symbol = self._analysis["symbols"].get(source.value.name)
                if symbol is not None and function.name == (symbol.codegen_name or source.value.name):
                    if self._function_has_indirect_effect(source):
                        return True
        return False

    def _cps_map_operation_layouts(self, expression):
        if expression.type == ASTType.BINARY_EXPRESSION and expression.children:
            return self._cps_map_operation_layouts(expression.children[0])
        signature = self._cps_effectful_call(expression)
        if signature is None:
            return {}
        return {
            (effect_name, operation): (parameters, returned)
            for effect_name in sorted(signature.effects - {"Blocking"})
            if (effect := self._effect_symbol(effect_name)) is not None
            for operation, (parameters, returned) in effect.operations.items()
        }

    def _emit_cps_mapped_step(self, step, increment, expression, *, deferred=False):
        layouts = self._cps_map_operation_layouts(expression)
        distinct = list(dict.fromkeys(layouts.values()))
        if not distinct:
            return self._emit_cps_map(step, increment, deferred=deferred)
        if len(distinct) == 1:
            parameters, operation_type = distinct[0]
            return self._emit_cps_map(
                step, increment, deferred=deferred, argument_types=parameters, operation_type=operation_type
            )
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        dispatcher = ir.Function(
            self.module,
            ir.FunctionType(step.type, (step.type, increment.type)),
            name=f".sigil.effect.map.dispatch.{len(self.module.globals)}",
        )
        dispatcher.linkage = "private"
        saved_builder = self._builder
        try:
            self._builder = ir.IRBuilder(dispatcher.append_basic_block("entry"))
            tag = self._builder.extract_value(dispatcher.args[0], 0)
            pending = dispatcher.append_basic_block("pending")
            completed = dispatcher.append_basic_block("completed")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), pending, completed
            )
            self._builder.position_at_end(completed)
            parameters, operation_type = distinct[0]
            self._builder.ret(
                self._emit_cps_map(
                    dispatcher.args[0],
                    dispatcher.args[1],
                    deferred=deferred,
                    argument_types=parameters,
                    operation_type=operation_type,
                    dispatcher=dispatcher,
                )
            )
            self._builder.position_at_end(pending)
            request = self._builder.extract_value(dispatcher.args[0], 2)
            frame = self._builder.bitcast(request, ir.LiteralStructType((pointer, pointer)).as_pointer())
            zero = ir.Constant(integer, 0)
            actual = self._builder.load(self._builder.gep(frame, (zero, zero)))
            strcmp = compiler_c_function(self.module, "strcmp")
            for (effect, operation), (parameters, operation_type) in layouts.items():
                matched = dispatcher.append_basic_block("operation_matched")
                following = dispatcher.append_basic_block("operation_next")
                expected = self._effect_operation_name(effect, operation)
                condition = self._builder.icmp_signed("==", self._builder.call(strcmp, (actual, expected)), zero)
                self._builder.cbranch(condition, matched, following)
                self._builder.position_at_end(matched)
                self._builder.ret(
                    self._emit_cps_map(
                        dispatcher.args[0],
                        dispatcher.args[1],
                        deferred=deferred,
                        argument_types=parameters,
                        operation_type=operation_type,
                        dispatcher=dispatcher,
                    )
                )
                self._builder.position_at_end(following)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()
        finally:
            self._builder = saved_builder
        return self._builder.call(dispatcher, (step, increment))

    def _emit_cps_map(
        self, step, increment, *, deferred=False, argument_types=(), operation_type=INT32, dispatcher=None
    ):
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        outcome_type = self._effect_outcome_type(INT32)
        argument_llvm_types = tuple(self._llvm_type(kind) for kind in argument_types)
        request_type = ir.LiteralStructType((pointer, pointer, *argument_llvm_types, pointer, increment.type))
        prefix_type = ir.LiteralStructType((pointer, pointer, *argument_llvm_types))
        callback_type = ir.FunctionType(outcome_type, (pointer, self._result_payload_llvm_type(operation_type)))
        action_type = ir.FunctionType(ir.VoidType(), (pointer,))
        name = f".sigil.effect.map.{len(self.module.globals)}"
        mapper = ir.Function(self.module, ir.FunctionType(outcome_type, (outcome_type, increment.type)), name=name)
        resume = ir.Function(self.module, callback_type, name=f"{name}.resume")
        retain = ir.Function(self.module, action_type, name=f"{name}.retain")
        drop = ir.Function(self.module, action_type, name=f"{name}.release")
        for function in (mapper, resume, retain, drop):
            function.linkage = "private"
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        zero = ir.Constant(integer, 0)
        child_field = (zero, ir.Constant(integer, 2 + len(argument_types)))
        saved_builder = self._builder
        try:
            self._builder = ir.IRBuilder(retain.append_basic_block("entry"))
            frame = self._builder.bitcast(retain.args[0], request_type.as_pointer())
            child_slot = self._builder.gep(frame, child_field)
            self._emit_cps_frame_actions([(self._builder.load(child_slot), child_slot, CLONE)])
            self._builder.ret_void()

            self._builder = ir.IRBuilder(drop.append_basic_block("entry"))
            frame = self._builder.bitcast(drop.args[0], request_type.as_pointer())
            child = self._builder.load(self._builder.gep(frame, child_field))
            self._emit_cps_frame_actions([(child, None, RELEASE)])
            self._builder.ret_void()

            self._builder = ir.IRBuilder(resume.append_basic_block("entry"))
            frame = self._builder.bitcast(resume.args[0], request_type.as_pointer())
            child_slot = self._builder.gep(frame, child_field)
            child = self._builder.load(child_slot)
            captured = self._builder.load(
                self._builder.gep(frame, (zero, ir.Constant(integer, 3 + len(argument_types))))
            )
            child_frame = self._builder.bitcast(child, prefix_type.as_pointer())
            callback = self._builder.load(self._builder.gep(child_frame, (zero, ir.Constant(integer, 1))))
            resumed = self._builder.call(
                self._builder.bitcast(callback, callback_type.as_pointer()), (child, resume.args[1])
            )
            tag = self._builder.extract_value(resumed, 0)
            complete = self._builder.or_(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)),
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)),
            )
            completed = resume.append_basic_block("child_completed")
            waiting = resume.append_basic_block("child_waiting")
            mapped_block = resume.append_basic_block("map_result")
            self._builder.cbranch(complete, completed, waiting)
            self._builder.position_at_end(completed)
            self._builder.call(release, (child,))
            self._builder.store(ir.Constant(pointer, None), child_slot)
            self._builder.branch(mapped_block)
            self._builder.position_at_end(waiting)
            self._builder.branch(mapped_block)
            self._builder.position_at_end(mapped_block)
            self._builder.ret(self._builder.call(dispatcher or mapper, (resumed, captured)))

            self._builder = ir.IRBuilder(mapper.append_basic_block("entry"))
            tag = self._builder.extract_value(mapper.args[0], 0)
            done = mapper.append_basic_block("done")
            pending = mapper.append_basic_block("pending")
            self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)), done, pending)
            self._builder.position_at_end(done)
            value = self._builder.extract_value(mapper.args[0], 1)
            operand = self._builder.call(mapper.args[1], (ir.Constant(pointer, None),)) if deferred else mapper.args[1]
            mapped = self._checked_integer_operation("+", value, operand)
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), mapped, 1))

            self._builder.position_at_end(pending)
            aborted = mapper.append_basic_block("aborted")
            suspended = mapper.append_basic_block("suspended")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)), aborted, suspended
            )
            self._builder.position_at_end(aborted)
            self._builder.ret(mapper.args[0])

            self._builder.position_at_end(suspended)
            valid = mapper.append_basic_block("valid")
            invalid = mapper.append_basic_block("invalid")
            self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), valid, invalid)
            self._builder.position_at_end(valid)
            child = self._builder.extract_value(mapper.args[0], 2)
            child_frame = self._builder.bitcast(child, prefix_type.as_pointer())
            operation = self._builder.load(self._builder.gep(child_frame, (zero, zero)))
            arguments = tuple(
                self._builder.load(self._builder.gep(child_frame, (zero, ir.Constant(integer, 2 + index))))
                for index in range(len(argument_types))
            )
            frame = self._entry_alloca(request_type, "effect.map.frame")
            source = ir.Constant(request_type, None)
            for index, field in enumerate(
                (operation, self._builder.bitcast(resume, pointer), *arguments, child, mapper.args[1])
            ):
                source = self._builder.insert_value(source, field, index)
            self._builder.store(source, frame)
            allocator = self.module.globals.get("sigil_effect_frame_new_owned") or ir.Function(
                self.module,
                ir.FunctionType(pointer, (pointer, ir.IntType(64), action_type.as_pointer(), action_type.as_pointer())),
                name="sigil_effect_frame_new_owned",
            )
            size = self._builder.ptrtoint(
                self._builder.gep(ir.Constant(request_type.as_pointer(), None), (ir.Constant(integer, 1),)),
                ir.IntType(64),
            )
            payload = self._builder.call(allocator, (self._builder.bitcast(frame, pointer), size, retain, drop))
            suspended_step = self._builder.insert_value(
                ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0
            )
            self._builder.ret(self._builder.insert_value(suspended_step, payload, 2))

            self._builder.position_at_end(invalid)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()
        finally:
            self._builder = saved_builder
        return self._builder.call(mapper, (step, increment))

    def _emit_runtime_cleanup_callback(self, statements):
        pointer = ir.IntType(8).as_pointer()
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer,)),
            name=f".sigil.effect.finally.{len(self.module.globals)}",
        )
        callback.linkage = "private"
        saved_builder = self._builder
        saved_locals = self._locals
        saved_types = self._local_semantic_types
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            for statement in statements:
                self._emit_effect_discarded(statement)
            self._builder.ret_void()
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        return callback

    def _emit_lambda_cps_entry(self, node, function, signature):
        if len(node.children) != 1:
            return False
        body = node.children[0]
        suffix = body if body.type == ASTType.BINARY_EXPRESSION and body.value == "+" else None
        perform = suffix.children[0] if suffix is not None else body
        operation_type = self._node_semantic_type(perform)
        if (
            perform.type != ASTType.PERFORM_EXPRESSION
            or signature.returns != operation_type
            or not self._cps_supported_operation_result(operation_type)
            or suffix is not None
            and (
                operation_type != INT32
                or suffix.children[1].type not in {ASTType.IDENTIFIER, ASTType.INTEGER_LITERAL}
                or suffix.children[1].type == ASTType.IDENTIFIER
                and (
                    suffix.children[1].value not in self._active_captures
                    and suffix.children[1].value not in self._locals
                    or self._node_semantic_type(suffix.children[1]) != INT32
                )
            )
            or any(
                not self._cps_supported_operation_result(self._node_semantic_type(argument))
                or not self._handle_computation_is_pure(argument)
                for argument in perform.children
            )
        ):
            return self._emit_lambda_cps_body(node, function, signature)
        pointer = ir.IntType(8).as_pointer()
        result_type = self._result_payload_llvm_type(signature.returns)
        outcome_type = self._effect_outcome_type(signature.returns)
        callback = ir.Function(
            self.module, ir.FunctionType(outcome_type, (pointer, result_type)), name=f"{function.name}.effect.resume"
        )
        callback.linkage = "private"
        saved_builder = self._builder
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), callback.args[1], 1))
        self._builder = saved_builder
        prepared = self._cps_operation_arguments(perform)
        frame = self._effect_step_request(
            perform,
            callback,
            arguments=tuple(value for value, _, _ in prepared),
            argument_types=tuple(kind for _, kind, _ in prepared),
        )
        for value, kind, borrowed in prepared:
            if not borrowed:
                self._release_managed(value, kind)
        suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
        step = self._builder.insert_value(suspended, frame, 2)
        if suffix is not None:
            step = self._emit_cps_map(
                step, self._emit_expression(suffix.children[1]), argument_types=tuple(kind for _, kind, _ in prepared)
            )
        self._release_active_lambda_parameters()
        self._builder.ret(step)
        return True

    def _emit_lambda_cps_body(self, node, function, signature):
        """Lower an effectful lambda body as a function whose parameters are its captures and its own.

        Continuations outlive the lambda call, so they cannot read the closure environment; passing each
        capture as a parameter lets the body keep it in its frame like any other local.
        """
        statement = ASTNode(ASTType.RETURN_STATEMENT, None, [node.children[0]], node.token)
        arguments = [self._builder.load(self._locals[parameter.name]) for parameter in node.value.params]
        outcome = self._emit_captured_cps_body(
            node, self._cps_surface_statement(statement), function, signature, arguments
        )
        self._release_active_lambda_parameters()
        self._builder.ret(outcome)
        return True

    def _emit_captured_cps_body(self, node, statements, function, signature, arguments, closures=()):
        """Call a function made of `statements` whose parameters are the captures, `closures` and those of `node`."""
        captures = sorted(self._active_captures.items())
        names = [*(name for name, _ in captures), *(name for name, _ in closures)]
        names.extend(parameter.name for parameter in node.value.params)
        body_signature = replace(
            signature,
            parameters=(
                *(capture_type for _, (_, capture_type, _) in captures),
                *(signature for _ in closures),
                *signature.parameters,
            ),
            parameter_names=(),
            defaults=(),
            default_effects=(),
        )
        declaration = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(f"{function.name}.body", [ASTTypeValue(name, None) for name in names], None),
            statements,
            node.token,
        )
        body = ir.Function(self.module, self._callable_function_type(body_signature), name=f"{function.name}.body")
        body.linkage = "private"
        saved = self._active_captures, getattr(self, "_active_lambda_parameters", [])
        saved_recursion = getattr(self, "_recursive_functions", {})
        self._active_captures, self._active_lambda_parameters, self._recursive_functions = {}, [], {}
        try:
            self._emit_effect_trap(declaration, body.name, body_signature)
        finally:
            self._active_captures, self._active_lambda_parameters = saved
            self._recursive_functions = saved_recursion
        passed = [function.args[0]]
        for _, (environment, _, index) in captures:
            field = self._builder.gep(
                environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            passed.append(self._builder.load(field))
        return self._builder.call(body, (*passed, *(value for _, value in closures), *arguments), name="body_outcome")

    def _emit_recursive_runtime_handle(
        self, node, *, propagate_unmatched=False, propagate_clause=False, shared_environment=None
    ):
        result_type = self._node_semantic_type(node)
        if self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        signature = self._runtime_cps_signature(node.children[0])
        if not self._cps_runtime_result_type(result_type) or signature is None:
            return None
        if propagate_unmatched and not self._cps_unmatched_operations_supported(signature):
            return None
        for clause in node.children[1:]:
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            operation_signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
            if (
                operation_signature is None
                or not self._cps_supported_operation_result(operation_signature[1])
                or not self._cps_operation_bindings_match(clause, INT32)
            ):
                return None
            if self._cps_clause_forwards_perform(clause) and operation_signature[1] != INT32:
                return None
        clauses = self._cps_dispatch_clauses(node, signature, forwards=True)
        if clauses is None:
            return None
        step = self._emit_expression(node.children[0])
        outcome_type = self._effect_outcome_type(result_type)
        if step.type != outcome_type:
            return None
        if shared_environment is None:
            captures = self._cps_outer_handler_captures(node)
            environment, layout = self._cps_handler_environment(captures)
        else:
            environment, layout, captures = shared_environment
        return self._emit_dispatched_handle(
            node,
            clauses,
            step,
            signature,
            (environment, layout, captures),
            forwards=True,
            propagates=propagate_unmatched or propagate_clause,
            shared=shared_environment is not None,
        )

    def _cps_unmatched_operations_supported(self, signature):
        """Report whether an outer handler can receive every operation of the computation."""
        for name in signature.effects - {"Blocking"}:
            effect = self._effect_symbol(name)
            if not isinstance(effect, EffectSymbol) or any(
                not self._cps_supported_operation_result(returned) for _, returned in effect.operations.values()
            ):
                return False
        return True
