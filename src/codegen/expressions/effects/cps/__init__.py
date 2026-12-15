"""Runtime dispatch for tagged effectful Callable results."""

from dataclasses import fields, is_dataclass

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol, FunctionSymbol
from src.analyzer.types import BOOL, INT32, FunctionType, OptionType, PrimitiveType
from src.codegen.expressions.effects.worklist import CLONE, RELEASE
from src.parser.schema import ASTNode, ASTType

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
    def _cps_dispatch_nodes(self, value):
        if isinstance(value, ASTNode):
            yield value
            yield from self._cps_dispatch_nodes(value.value)
            yield from self._cps_dispatch_nodes(value.children)
            for key in ("junction_receiver_expression", "expanded_expression"):
                yield from self._cps_dispatch_nodes(value.metadata.get(key))
        elif isinstance(value, dict):
            for child in value.values():
                yield from self._cps_dispatch_nodes(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from self._cps_dispatch_nodes(child)
        elif is_dataclass(value) and not isinstance(value, type):
            for field in fields(value):
                yield from self._cps_dispatch_nodes(getattr(value, field.name))

    def _cps_dispatch_pure_direct_call(self, call, seen=frozenset()):
        symbol = call.metadata.get("resolved_symbol")
        signature = getattr(symbol, "type", None)
        if (
            not isinstance(symbol, FunctionSymbol)
            or self._analysis["symbols"].get(call.value) is not symbol
            or not isinstance(signature, FunctionType)
            or signature.effects
            or any(signature.default_effects)
            or symbol.declaration is None
            or (symbol.codegen_name or symbol.name) in self._decorated_function_slots
            or call.value in seen
        ):
            return False
        return all(
            child.type
            not in {
                ASTType.PERFORM_EXPRESSION,
                ASTType.HANDLE_EXPRESSION,
                ASTType.TRY_STATEMENT,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.LAMBDA_EXPRESSION,
                ASTType.PIPE_EXPRESSION,
                ASTType.CUSTOM_NUMERIC_LITERAL,
            }
            and (
                child.type != ASTType.CALL_EXPRESSION or self._cps_dispatch_pure_direct_call(child, seen | {call.value})
            )
            for child in self._cps_dispatch_nodes(symbol.declaration)
        )

    def _cps_dispatch_implicit_call(self, node):
        """Report expressions that may call an effectful default or ``to_string``."""
        return node.type == ASTType.RECORD_LITERAL or (
            node.type == ASTType.STRING_TEMPLATE
            and not all(isinstance(self._node_semantic_type(piece), PrimitiveType) for piece in node.children)
        )

    def _cps_dispatch_clause_suffix(self, clause, result_type):
        if result_type != INT32 or len(clause.children) < 2:
            return None
        binding, returned = clause.children[-2:]
        if (
            binding.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or self._node_semantic_type(binding) != INT32
            or len(binding.children) != 1
            or binding.children[0].type != ASTType.RESUME_EXPRESSION
            or returned.type != ASTType.RETURN_STATEMENT
            or len(returned.children) != 1
        ):
            return None
        expression = returned.children[0]
        if (
            expression.type != ASTType.BINARY_EXPRESSION
            or expression.value != "+"
            or len(expression.children) != 2
            or expression.children[0].type != ASTType.IDENTIFIER
            or expression.children[0].value != binding.value.name
            or expression.children[1].type != ASTType.INTEGER_LITERAL
            or self._node_semantic_type(expression) != INT32
        ):
            return None
        return binding, expression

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

    def _emit_cps_handler_bind(
        self,
        runner,
        step,
        operation_type=None,
        operation_types=None,
        argument_types=(),
        override_operation=None,
        environment=None,
        share_environment=False,
    ):
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        zero = ir.Constant(integer, 0)
        outcome_type = step.type
        frame_type = ir.LiteralStructType(
            (pointer, pointer, *argument_types, pointer, pointer, *((pointer,) if environment is not None else ()))
        )
        prefix_type = ir.LiteralStructType((pointer, pointer, *argument_types))
        action_type = ir.FunctionType(ir.VoidType(), (pointer,))
        name = f".sigil.effect.delegate.{len(self.module.globals)}"
        binder = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (outcome_type, pointer) if environment is not None else (outcome_type,)),
            name=name,
        )
        result_types = list(dict.fromkeys(operation_types.values())) if operation_types else [operation_type or integer]
        resumes = [
            ir.Function(
                self.module, ir.FunctionType(outcome_type, (pointer, result_type)), name=f"{name}.resume.{index}"
            )
            for index, result_type in enumerate(result_types)
        ]
        retain = ir.Function(self.module, action_type, name=f"{name}.retain")
        drop = ir.Function(self.module, action_type, name=f"{name}.release")
        for function in (binder, *resumes, retain, drop):
            function.linkage = "private"
        clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
        )
        hold = self.module.globals.get("sigil_effect_frame_hold") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_hold"
        )
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        child_index = (zero, ir.Constant(integer, 2 + len(argument_types)))
        ancestor_index = (zero, ir.Constant(integer, 3 + len(argument_types)))
        environment_index = (zero, ir.Constant(integer, 4 + len(argument_types)))
        saved_builder = self._builder
        try:
            self._builder = ir.IRBuilder(retain.append_basic_block("entry"))
            frame = self._builder.bitcast(retain.args[0], frame_type.as_pointer())
            indices = (child_index, ancestor_index, *((environment_index,) if environment is not None else ()))
            actions = []
            for index in indices:
                slot = self._builder.gep(frame, index)
                actions.append((self._builder.load(slot), slot, CLONE))
            self._emit_cps_frame_actions(actions)
            self._builder.ret_void()

            self._builder = ir.IRBuilder(drop.append_basic_block("entry"))
            frame = self._builder.bitcast(drop.args[0], frame_type.as_pointer())
            actions = [(self._builder.load(self._builder.gep(frame, index)), None, RELEASE) for index in indices]
            self._emit_cps_frame_actions(actions)
            self._builder.ret_void()

            for resume in resumes:
                self._builder = ir.IRBuilder(resume.append_basic_block("entry"))
                frame = self._builder.bitcast(resume.args[0], frame_type.as_pointer())
                child_slot = self._builder.gep(frame, child_index)
                child = self._builder.load(child_slot)
                child_frame = self._builder.bitcast(child, prefix_type.as_pointer())
                callback_type = ir.FunctionType(outcome_type, (pointer, resume.args[1].type))
                callback = self._builder.load(self._builder.gep(child_frame, (zero, ir.Constant(integer, 1))))
                resumed = self._builder.call(
                    self._builder.bitcast(callback, callback_type.as_pointer()), (child, resume.args[1])
                )
                routed = self._builder.call(
                    runner,
                    (resumed, self._builder.load(self._builder.gep(frame, environment_index)))
                    if environment is not None
                    else (resumed,),
                )
                tag = self._builder.extract_value(routed, 0)
                complete = self._builder.or_(
                    self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)),
                    self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)),
                )
                done = resume.append_basic_block("completed")
                pending = resume.append_basic_block("suspended")
                self._builder.cbranch(complete, done, pending)
                self._builder.position_at_end(done)
                self._builder.call(release, (child,))
                self._builder.store(ir.Constant(pointer, None), child_slot)
                self._builder.ret(routed)
                self._builder.position_at_end(pending)
                next_request = self._builder.extract_value(routed, 2)
                set_ancestor = self.module.globals.get("sigil_effect_frame_set_ancestor") or ir.Function(
                    self.module,
                    ir.FunctionType(ir.VoidType(), (pointer, pointer)),
                    name="sigil_effect_frame_set_ancestor",
                )
                self._builder.call(set_ancestor, (next_request, resume.args[0]))
                self._builder.ret(routed)

            self._builder = ir.IRBuilder(binder.append_basic_block("entry"))
            child = self._builder.extract_value(binder.args[0], 2)
            child_frame = self._builder.bitcast(child, prefix_type.as_pointer())
            operation = (
                self._effect_operation_name(*override_operation)
                if override_operation is not None
                else self._builder.load(self._builder.gep(child_frame, (zero, zero)))
            )
            if operation_types:
                strcmp = self.module.globals.get("strcmp") or ir.Function(
                    self.module, ir.FunctionType(integer, (pointer, pointer)), name="strcmp"
                )
                selected = self._entry_alloca(pointer, "effect.resume.callback")
                chosen = binder.append_basic_block("callback_chosen")
                invalid = binder.append_basic_block("unknown_operation")
                for (effect, method), result_type in operation_types.items():
                    expected = self._effect_operation_name(effect, method)
                    matches = self._builder.icmp_signed("==", self._builder.call(strcmp, (operation, expected)), zero)
                    accepted = binder.append_basic_block("operation_matched")
                    next_operation = binder.append_basic_block("next_operation")
                    self._builder.cbranch(matches, accepted, next_operation)
                    self._builder.position_at_end(accepted)
                    self._builder.store(
                        self._builder.bitcast(resumes[result_types.index(result_type)], pointer), selected
                    )
                    self._builder.branch(chosen)
                    self._builder.position_at_end(next_operation)
                self._builder.branch(invalid)
                self._builder.position_at_end(invalid)
                trap = self.module.globals.get("llvm.trap") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                )
                self._builder.call(trap, ())
                self._builder.unreachable()
                self._builder.position_at_end(chosen)
                callback = self._builder.load(selected)
            else:
                callback = self._builder.bitcast(resumes[0], pointer)
            arguments = [
                self._builder.load(self._builder.gep(child_frame, (zero, ir.Constant(integer, 2 + index))))
                for index in range(len(argument_types))
            ]
            frame = self._entry_alloca(frame_type, "effect.delegate.frame")
            source = ir.Constant(frame_type, None)
            fields = (operation, callback, *arguments, child)
            if environment is not None:
                retain_environment = hold if share_environment else clone
                fields += (ir.Constant(pointer, None), self._builder.call(retain_environment, (binder.args[1],)))
            for index, field in enumerate(fields):
                source = self._builder.insert_value(source, field, index)
            self._builder.store(source, frame)
            allocator = self.module.globals.get("sigil_effect_frame_new_owned") or ir.Function(
                self.module,
                ir.FunctionType(pointer, (pointer, ir.IntType(64), action_type.as_pointer(), action_type.as_pointer())),
                name="sigil_effect_frame_new_owned",
            )
            size = self._builder.ptrtoint(
                self._builder.gep(ir.Constant(frame_type.as_pointer(), None), (ir.Constant(integer, 1),)),
                ir.IntType(64),
            )
            payload = self._builder.call(allocator, (self._builder.bitcast(frame, pointer), size, retain, drop))
            wrapped = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(wrapped, payload, 2))
        finally:
            self._builder = saved_builder
        return self._builder.call(binder, (step, environment) if environment is not None else (step,))

    def _cps_map_operation_layouts(self, expression):
        if expression.type == ASTType.BINARY_EXPRESSION and expression.children:
            return self._cps_map_operation_layouts(expression.children[0])
        signature = self._cps_effectful_call(expression)
        if signature is None:
            return {}
        return {
            (effect_name, operation): (parameters, returned)
            for effect_name in signature.effects - {"Blocking"}
            if (effect := self._effect_symbol(effect_name)) is not None
            for operation, (parameters, returned) in effect.operations.items()
        }

    def _emit_cps_mapped_step(self, step, increment, expression, *, deferred=False):
        layouts = self._cps_map_operation_layouts(expression)
        distinct = set(layouts.values())
        if not distinct:
            return self._emit_cps_map(step, increment, deferred=deferred)
        if len(distinct) == 1:
            parameters, operation_type = next(iter(distinct))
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
            parameters, operation_type = next(iter(distinct))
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
            strcmp = self.module.globals.get("strcmp") or ir.Function(
                self.module, ir.FunctionType(integer, (pointer, pointer)), name="strcmp"
            )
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
                value = self._emit_expression(statement)
                self._release_managed(value, self._node_semantic_type(statement))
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
            return False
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

    def _emit_recursive_runtime_handle(
        self, node, *, propagate_unmatched=False, propagate_clause=False, shared_environment=None
    ):
        result_type = self._node_semantic_type(node)
        if self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        signature = self._runtime_cps_signature(node.children[0])
        if not self._cps_runtime_result_type(result_type) or signature is None:
            return None
        operation_types = {}
        layouts = {}
        argument_types = None
        mixed_arguments = False
        if propagate_unmatched:
            for name in signature.effects - {"Blocking"}:
                effect = self._effect_symbol(name)
                if not isinstance(effect, EffectSymbol) or any(
                    not self._cps_supported_operation_result(operation[1]) for operation in effect.operations.values()
                ):
                    return None
                for operation, (parameters, returned) in effect.operations.items():
                    current = tuple(self._llvm_type(parameter) for parameter in parameters)
                    operation_types[(name, operation)] = self._result_payload_llvm_type(returned)
                    layouts[(name, operation)] = (self._result_payload_llvm_type(returned), current)
                    if argument_types is not None and current != argument_types:
                        mixed_arguments = True
                    if argument_types is None:
                        argument_types = current
        for clause in node.children[1:]:
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            operation_signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
            if (
                operation_signature is None
                or not self._cps_supported_operation_result(operation_signature[1])
                or not self._cps_operation_bindings_match(clause, INT32)
            ):
                return None
            if self._cps_clause_forwards_perform(clause):
                if operation_signature[1] != INT32:
                    return None
                continue
            if self._cps_clause_requires_stage(clause, signature, propagate_unmatched):
                continue
            for index, statement in enumerate(clause.children):
                if statement.type == ASTType.CONDITIONAL_STATEMENT:
                    if not self._cps_clause_conditional_supported(
                        statement, result_type, operation_signature[1], clause.children[index + 1 :]
                    ):
                        return None
                    break
                if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    if not self._cps_clause_binding_supported(statement, result_type, operation_signature[1]):
                        return None
                    continue
                elif self._cps_clause_scalar_match(statement, result_type, operation_signature[1]):
                    continue
                elif self._cps_clause_pure_loop(statement, operation_signature[1]) and not (
                    (propagate_unmatched or propagate_clause)
                    and any(child.type == ASTType.RESUME_EXPRESSION for child in self._nodes(statement))
                ):
                    continue
                elif statement.type == ASTType.RETURN_STATEMENT and statement.children:
                    action = statement.children[0]
                elif self._cps_clause_pure_step(statement):
                    continue
                else:
                    action = statement
                if action.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}:
                    expression = action.children[0]
                elif statement.type == ASTType.RETURN_STATEMENT:
                    expression = action
                else:
                    return None
                expected_type = operation_signature[1] if action.type == ASTType.RESUME_EXPRESSION else result_type
                if not self._handle_computation_is_pure(expression) or (
                    self._llvm_type(self._node_semantic_type(expression)) != self._llvm_type(expected_type)
                    and not isinstance(expected_type, OptionType)
                    and not self._cps_clause_value_supported(expression, expected_type)
                ):
                    return None

        step = self._emit_expression(node.children[0])
        outcome_type = self._effect_outcome_type(result_type)
        if step.type != outcome_type:
            return None
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        if shared_environment is None:
            captures = self._cps_outer_handler_captures(node)
            environment, layout = self._cps_handler_environment(captures)
        else:
            environment, layout, captures = shared_environment
        if propagate_unmatched or propagate_clause:
            clauses = self._cps_dispatch_clauses(node, signature, propagate_unmatched, forwards=True)
            if clauses is not None:
                result = self._emit_dispatched_handle(
                    node, clauses, step, signature, (environment, layout, captures), forwards=True, propagates=True
                )
                if shared_environment is None:
                    self._cps_release_handler_environment(environment, layout, captures)
                return result
        runner = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (outcome_type, pointer) if captures else (outcome_type,)),
            name=f".sigil.effect.run.{len(self.module.globals)}",
        )
        runner.linkage = "private"
        boundary = self._cps_handler_boundary(runner) if propagate_unmatched or propagate_clause else None
        saved_builder = self._builder
        saved_locals = self._locals
        saved_types = self._local_semantic_types
        previous_shared_handler = getattr(self, "_cps_shared_handler", None)
        previous_resume_request, self._cps_resume_request = self._cps_resume_request, None
        self._cps_shared_handler = (layout, captures) if shared_environment is not None else None
        computation = node.children[0]
        source = (
            next(
                (
                    declaration
                    for declaration in self._ast.get("body", ())
                    if declaration.type == ASTType.FUNCTION_DECLARATION
                    and declaration.value.name == computation.value
                    and computation.metadata.get("resolved_symbol")
                    is self._analysis["symbols"].get(declaration.value.name)
                ),
                None,
            )
            if computation.type == ASTType.CALL_EXPRESSION
            else None
        )
        handled = {
            (str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1]))
            for clause in node.children[1:]
        }
        iterative = (
            source is not None
            and id(source) not in self._decorator_chains
            and all(
                child.type not in {ASTType.TRY_STATEMENT, ASTType.HANDLE_EXPRESSION}
                and not (propagate_unmatched and self._cps_dispatch_implicit_call(child))
                and (child.type != ASTType.CALL_EXPRESSION or self._cps_dispatch_pure_direct_call(child))
                and (
                    child.type != ASTType.PERFORM_EXPRESSION
                    or (str(child.metadata.get("resolved_effect", child.value[0])), str(child.value[1])) in handled
                )
                for child in self._cps_dispatch_nodes(source)
            )
            and bool(node.children[1:])
            and all(
                clause.children
                and (
                    clause.children[-1].type == ASTType.RETURN_STATEMENT
                    and clause.children[-1].children
                    and clause.children[-1].children[0].type == ASTType.RESUME_EXPRESSION
                    and all(self._cps_clause_pure_step(statement) for statement in clause.children[:-1])
                    or self._cps_dispatch_clause_suffix(clause, result_type) is not None
                    and all(self._cps_clause_pure_step(statement) for statement in clause.children[:-2])
                )
                and all(
                    child.children and self._handle_computation_is_pure(child.children[0])
                    for child in self._cps_dispatch_nodes(clause)
                    if child.type == ASTType.RESUME_EXPRESSION
                )
                for clause in node.children[1:]
            )
        )
        self._builder = ir.IRBuilder(runner.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            self._cps_restore_handler_captures(runner, layout, captures)
            if shared_environment is not None:
                self._cps_shared_handler = (
                    layout,
                    {name: (index, self._locals[name]) for index, (name, _, _) in enumerate(captures)},
                )
            if iterative:
                node_type = ir.LiteralStructType((pointer, pointer, pointer, pointer))
                pending_slot = self._entry_alloca(pointer, "effect.pending.releases")
                current_slot = self._entry_alloca(outcome_type, "effect.current")
                result_slot = self._entry_alloca(outcome_type, "effect.result")
                self._builder.store(ir.Constant(pointer, None), pending_slot)
                self._builder.store(runner.args[0], current_slot)
                dispatch = runner.append_basic_block("dispatch")
                unwind = runner.append_basic_block("unwind")
                unwind_item = runner.append_basic_block("unwind_item")
                unwind_done = runner.append_basic_block("unwind_done")
                self._builder.branch(dispatch)
                self._builder.position_at_end(dispatch)
                current = self._builder.load(current_slot)
            else:
                current = runner.args[0]

            def finish(value):
                if iterative:
                    self._builder.store(value, result_slot)
                    self._builder.branch(unwind)
                else:
                    self._builder.ret(value)

            tag = self._builder.extract_value(current, 0)
            complete = self._builder.or_(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)),
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)),
            )
            done = runner.append_basic_block("done")
            suspended = runner.append_basic_block("suspended")
            invalid = runner.append_basic_block("unhandled")
            self._builder.cbranch(complete, done, suspended)
            self._builder.position_at_end(done)
            finish(current)
            self._builder.position_at_end(suspended)
            active = runner.append_basic_block("active")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), active, invalid
            )
            self._builder.position_at_end(active)
            request = self._builder.extract_value(current, 2)
            request_type = ir.LiteralStructType((pointer, pointer))
            frame = self._builder.bitcast(request, request_type.as_pointer())
            zero = ir.Constant(ir.IntType(32), 0)
            operation = self._builder.load(self._builder.gep(frame, (zero, zero)))
            callback = self._builder.load(self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), 1))))
            strcmp = self.module.globals.get("strcmp") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
            )
            clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
            )
            release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
            )

            def resume_with(argument):
                copied = self._builder.call(clone, (request,))
                value = self._cps_resume_value(argument, operation_type)
                self._cps_retain_resumed_argument(value, operation_type, argument)
                resumed = self._builder.call(
                    self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value)
                )
                result = self._builder.call(runner, (resumed, runner.args[1]) if captures else (resumed,))
                self._builder.call(release, (copied,))
                completed = self._builder.icmp_unsigned(
                    "==", self._builder.extract_value(result, 0), ir.Constant(ir.IntType(8), 0)
                )
                exit_block = runner.append_basic_block("resume_exited")
                completed_block = runner.append_basic_block("resume_completed")
                self._builder.cbranch(completed, completed_block, exit_block)
                self._builder.position_at_end(exit_block)
                self._builder.call(release, (request,))
                self._builder.ret(result)
                self._builder.position_at_end(completed_block)
                return self._builder.extract_value(result, 1)

            for clause in node.children[1:]:
                effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
                operation_type = effect.operations[clause.value[1]][1]
                callback_type = ir.FunctionType(outcome_type, (pointer, self._result_payload_llvm_type(operation_type)))
                expected = self._effect_operation_name(
                    str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1])
                )
                same = self._builder.icmp_signed(
                    "==", self._builder.call(strcmp, (operation, expected)), ir.Constant(ir.IntType(32), 0)
                )
                matched = runner.append_basic_block("clause")
                next_clause = runner.append_basic_block("next_clause")
                self._builder.cbranch(same, matched, next_clause)
                self._builder.position_at_end(matched)
                if iterative:
                    clause_locals, clause_types = self._locals, self._local_semantic_types
                    self._locals, self._local_semantic_types = dict(clause_locals), dict(clause_types)
                    try:
                        self._cps_bind_operation_arguments(request, clause, INT32)
                        suffix = self._cps_dispatch_clause_suffix(clause, result_type)
                        for statement in clause.children[: -2 if suffix else -1]:
                            self._cps_clause_step(statement, None)
                        argument = (suffix[0] if suffix else clause.children[-1]).children[0].children[0]
                        value = self._cps_resume_value(argument, operation_type)
                        self._cps_retain_resumed_argument(value, operation_type, argument)
                        copied = self._builder.call(clone, (request,))
                        resumed = self._builder.call(
                            self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value)
                        )
                        suffix_callback = ir.Constant(pointer, None)
                        if suffix:
                            suffix_function = ir.Function(
                                self.module,
                                ir.FunctionType(integer, (integer,)),
                                name=f"{runner.name}.suffix.{len(self.module.globals)}",
                            )
                            suffix_function.linkage = "private"
                            current_builder, current_locals = self._builder, self._locals
                            self._builder = ir.IRBuilder(suffix_function.append_basic_block("entry"))
                            self._locals = {}
                            slot = self._entry_alloca(integer, suffix[0].value.name)
                            self._builder.store(suffix_function.args[0], slot)
                            self._locals[suffix[0].value.name] = slot
                            self._builder.ret(self._emit_expression(suffix[1]))
                            self._builder, self._locals = current_builder, current_locals
                            suffix_callback = self._builder.bitcast(suffix_function, pointer)
                        malloc = self.module.globals.get("malloc") or ir.Function(
                            self.module, ir.FunctionType(pointer, (ir.IntType(64),)), name="malloc"
                        )
                        size = self._builder.ptrtoint(
                            self._builder.gep(ir.Constant(node_type.as_pointer(), None), (ir.Constant(integer, 1),)),
                            ir.IntType(64),
                        )
                        item = self._builder.call(malloc, (size,))
                        allocation_failed = runner.append_basic_block("pending_alloc_failed")
                        allocation_ok = runner.append_basic_block("pending_alloc_ok")
                        self._builder.cbranch(
                            self._builder.icmp_unsigned("==", item, ir.Constant(pointer, None)),
                            allocation_failed,
                            allocation_ok,
                        )
                        self._builder.position_at_end(allocation_failed)
                        abort = self.module.globals.get("abort") or ir.Function(
                            self.module, ir.FunctionType(ir.VoidType(), ()), name="abort"
                        )
                        self._builder.call(abort, ())
                        self._builder.unreachable()
                        self._builder.position_at_end(allocation_ok)
                        item_frame = self._builder.bitcast(item, node_type.as_pointer())
                        for index, field in enumerate(
                            (copied, request, self._builder.load(pending_slot), suffix_callback)
                        ):
                            self._builder.store(
                                field, self._builder.gep(item_frame, (zero, ir.Constant(integer, index)))
                            )
                        self._builder.store(item, pending_slot)
                        self._builder.store(resumed, current_slot)
                        self._builder.branch(dispatch)
                    finally:
                        self._locals, self._local_semantic_types = clause_locals, clause_types
                    self._builder.position_at_end(next_clause)
                    continue
                if self._cps_clause_forwards_perform(clause):
                    performed = clause.children[0].children[0]
                    operation_name = (
                        str(performed.metadata.get("resolved_effect", performed.value[0])),
                        str(performed.value[1]),
                    )
                    self._builder.ret(
                        self._emit_cps_handler_bind(
                            boundary,
                            runner.args[0],
                            override_operation=operation_name,
                            environment=runner.args[1] if captures else None,
                            share_environment=shared_environment is not None,
                        )
                    )
                    self._builder.position_at_end(next_clause)
                    continue
                if self._cps_clause_requires_stage(clause, signature, propagate_unmatched):
                    self._builder.ret(
                        self._emit_cps_clause_flow(
                            clause, runner, request, signature, runner.args[1] if captures else None
                        )
                    )
                    self._builder.position_at_end(next_clause)
                    continue
                clause_locals = self._locals
                clause_types = self._local_semantic_types
                self._locals, self._local_semantic_types = dict(clause_locals), dict(clause_types)
                try:
                    self._cps_bind_operation_arguments(request, clause, INT32)
                    for index, statement in enumerate(clause.children):
                        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                            initial = statement.children[0]
                            result = (
                                resume_with(initial.children[0])
                                if initial.type == ASTType.RESUME_EXPRESSION
                                else self._emit_expression(initial)
                            )
                            destination = self._node_semantic_type(statement)
                            source_type = (
                                result_type
                                if initial.type == ASTType.RESUME_EXPRESSION
                                else self._node_semantic_type(initial)
                            )
                            if self._type_substitutions:
                                destination = self._substitute_type(destination, self._type_substitutions)
                                source_type = self._substitute_type(source_type, self._type_substitutions)
                            if result.type != self._llvm_type(destination):
                                result = self._coerce_option_payload(result, destination, source_type=source_type)
                            local = self._entry_alloca(result.type, statement.value.name)
                            self._builder.store(result, local)
                            self._locals[statement.value.name] = local
                            self._local_semantic_types[statement.value.name] = destination
                        elif self._cps_clause_step_before_end(statement, clause):
                            self._cps_clause_step(statement, resume_with)
                        elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                            self._cps_clause_emit_conditional(
                                statement,
                                runner,
                                resume_with,
                                result_type,
                                outcome_type,
                                request,
                                release,
                                clause.children[index + 1 :],
                            )
                            break
                        elif statement.type == ASTType.MATCH_STATEMENT or self._cps_clause_return_match(statement):
                            self._cps_clause_emit_match(statement, runner, resume_with, request, release)
                        elif statement.type == ASTType.FOR_STATEMENT:
                            self._cps_clause_emit_loop(statement, runner, resume_with)
                        else:
                            action = statement.children[0] if statement.type == ASTType.RETURN_STATEMENT else statement
                            self._cps_finish_scalar_handler(
                                action, resume_with, result_type, outcome_type, request, release
                            )
                finally:
                    self._locals = clause_locals
                    self._local_semantic_types = clause_types
                if not self._builder.block.is_terminated:
                    raise self._error("Continuation lowering requires a terminal handler clause")
                self._builder.position_at_end(next_clause)
            if propagate_unmatched:
                wrapped = (
                    self._emit_heterogeneous_handler_bind(
                        boundary,
                        current,
                        layouts,
                        runner.args[1] if captures else None,
                        share_environment=shared_environment is not None,
                    )
                    if mixed_arguments
                    else self._emit_cps_handler_bind(
                        boundary,
                        current,
                        operation_types=operation_types,
                        argument_types=argument_types or (),
                        environment=runner.args[1] if captures else None,
                        share_environment=shared_environment is not None,
                    )
                )
                finish(wrapped)
            else:
                self._builder.branch(invalid)
            self._builder.position_at_end(invalid)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()
            if iterative:
                free = self.module.globals.get("free") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="free"
                )
                self._builder.position_at_end(unwind)
                item = self._builder.load(pending_slot)
                self._builder.cbranch(
                    self._builder.icmp_unsigned("==", item, ir.Constant(pointer, None)), unwind_done, unwind_item
                )
                self._builder.position_at_end(unwind_item)
                item_frame = self._builder.bitcast(item, node_type.as_pointer())
                self._builder.call(release, (self._builder.load(self._builder.gep(item_frame, (zero, zero))),))
                if result_type == INT32:
                    suffix_callback = self._builder.load(self._builder.gep(item_frame, (zero, ir.Constant(integer, 3))))
                    result = self._builder.load(result_slot)
                    apply_suffix = runner.append_basic_block("unwind_suffix")
                    release_request = runner.append_basic_block("unwind_release")
                    self._builder.cbranch(
                        self._builder.and_(
                            self._builder.icmp_unsigned("!=", suffix_callback, ir.Constant(pointer, None)),
                            self._builder.icmp_unsigned(
                                "==", self._builder.extract_value(result, 0), ir.Constant(ir.IntType(8), 0)
                            ),
                        ),
                        apply_suffix,
                        release_request,
                    )
                    self._builder.position_at_end(apply_suffix)
                    suffix_type = ir.FunctionType(integer, (integer,))
                    value = self._builder.call(
                        self._builder.bitcast(suffix_callback, suffix_type.as_pointer()),
                        (self._builder.extract_value(result, 1),),
                    )
                    self._builder.store(self._builder.insert_value(result, value, 1), result_slot)
                    self._builder.branch(release_request)
                    self._builder.position_at_end(release_request)
                self._builder.call(
                    release, (self._builder.load(self._builder.gep(item_frame, (zero, ir.Constant(integer, 1)))),)
                )
                self._builder.store(
                    self._builder.load(self._builder.gep(item_frame, (zero, ir.Constant(integer, 2)))), pending_slot
                )
                self._builder.call(free, (item,))
                self._builder.branch(unwind)
                self._builder.position_at_end(unwind_done)
                self._builder.ret(self._builder.load(result_slot))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
            self._cps_shared_handler = previous_shared_handler
            self._cps_resume_request = previous_resume_request
        result = self._builder.call(boundary or runner, (step, environment) if captures else (step,))
        if shared_environment is None:
            self._cps_release_handler_environment(environment, layout, captures)
        return result if boundary is not None else self._builder.extract_value(result, 1)

    def _emit_multi_clause_runtime_handle(self, node):
        result_type = self._node_semantic_type(node)
        if (
            node.children[0].type != ASTType.CALL_EXPRESSION
            or self._llvm_type(result_type) != ir.IntType(32)
            or self._runtime_cps_signature(node.children[0]) is None
        ):
            return None
        clauses = node.children[1:]
        for clause in clauses:
            if len(clause.children) != 1 or not self._cps_operation_bindings_match(clause, INT32):
                return None
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            operation_signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
            if operation_signature is None or operation_signature[1] not in {INT32, BOOL}:
                return None
            action = clause.children[0]
            if action.type == ASTType.RETURN_STATEMENT and action.children:
                action = action.children[0]
            argument_type = result_type if action.type == ASTType.ABORT_EXPRESSION else operation_signature[1]
            if action.type not in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION} or (
                not self._handle_computation_is_pure(action.children[0])
                or self._llvm_type(self._node_semantic_type(action.children[0])) != self._llvm_type(argument_type)
            ):
                return None

        pointer = ir.IntType(8).as_pointer()
        step = self._emit_expression(node.children[0])
        outcome_type = self._effect_outcome_type(result_type)
        if step.type != outcome_type:
            return None
        current_slot = self._entry_alloca(outcome_type, "effect.current")
        self._builder.store(step, current_slot)
        loop = self._builder.function.append_basic_block("effect_dispatch_loop")
        pending = self._builder.function.append_basic_block("effect_dispatch_pending")
        matched = self._builder.function.append_basic_block("effect_dispatch_done")
        invalid = self._builder.function.append_basic_block("effect_dispatch_invalid")
        self._builder.branch(loop)
        self._builder.position_at_end(loop)
        current = self._builder.load(current_slot)
        tag = self._builder.extract_value(current, 0)
        completed = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0))
        aborted = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2))
        self._builder.cbranch(self._builder.or_(completed, aborted), matched, pending)
        self._builder.position_at_end(pending)
        active = self._builder.function.append_basic_block("effect_dispatch_active")
        self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), active, invalid)
        self._builder.position_at_end(active)
        request = self._builder.extract_value(current, 2)
        request_type = ir.LiteralStructType((pointer, pointer))
        payload = self._builder.bitcast(request, request_type.as_pointer())
        zero = ir.Constant(ir.IntType(32), 0)
        operation = self._builder.load(self._builder.gep(payload, (zero, zero)))
        callback = self._builder.load(self._builder.gep(payload, (zero, ir.Constant(ir.IntType(32), 1))))
        strcmp = self.module.globals.get("strcmp") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
        )
        clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
        )
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        for clause in clauses:
            expected = self._effect_operation_name(
                str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1])
            )
            same = self._builder.icmp_signed(
                "==", self._builder.call(strcmp, (operation, expected)), ir.Constant(ir.IntType(32), 0)
            )
            selected = self._builder.function.append_basic_block("effect_dispatch_clause")
            next_clause = self._builder.function.append_basic_block("effect_dispatch_next")
            self._builder.cbranch(same, selected, next_clause)
            self._builder.position_at_end(selected)
            prior_locals = self._locals
            prior_types = self._local_semantic_types
            self._locals = dict(prior_locals)
            self._local_semantic_types = dict(prior_types)
            self._cps_bind_operation_arguments(request, clause, INT32)
            action = clause.children[0]
            if action.type == ASTType.RETURN_STATEMENT:
                action = action.children[0]
            if action.type == ASTType.ABORT_EXPRESSION:
                value = self._emit_expression(action.children[0])
                self._builder.call(release, (request,))
                exited = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 2), 0)
                self._builder.store(self._builder.insert_value(exited, value, 1), current_slot)
                self._builder.branch(loop)
                self._locals = prior_locals
                self._local_semantic_types = prior_types
                self._builder.position_at_end(next_clause)
                continue
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            callback_type = ir.FunctionType(
                outcome_type, (pointer, self._llvm_type(effect.operations[clause.value[1]][1]))
            )
            copied = self._builder.call(clone, (request,))
            value = self._emit_expression(action.children[0])
            resumed = self._builder.call(self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value))
            self._builder.call(release, (copied,))
            self._builder.call(release, (request,))
            self._builder.store(resumed, current_slot)
            self._builder.branch(loop)
            self._locals = prior_locals
            self._local_semantic_types = prior_types
            self._builder.position_at_end(next_clause)
        self._builder.branch(invalid)
        self._builder.position_at_end(invalid)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(matched)
        return self._builder.extract_value(current, 1)
