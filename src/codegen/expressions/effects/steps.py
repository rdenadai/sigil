"""CPS entry points for effectful functions with a direct suspension."""

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import BOOL, INT32, NONE, STRING, ClassType, FunctionType
from src.codegen.expressions.effects import EffectsCodegenMixin
from src.codegen.expressions.effects.cps import RuntimeCPSCodegenMixin
from src.codegen.expressions.effects.cps.flow import LinearCPSCodegenMixin
from src.codegen.expressions.effects.cps.managed import ManagedCPSCodegenMixin
from src.codegen.expressions.effects.cps.none import NoneCPSCodegenMixin
from src.codegen.expressions.effects.worklist import CLONE, RELEASE
from src.parser.schema import ASTNode, ASTType


class EffectStepCodegenMixin(
    LinearCPSCodegenMixin, NoneCPSCodegenMixin, ManagedCPSCodegenMixin, RuntimeCPSCodegenMixin, EffectsCodegenMixin
):
    def _emit_runtime_effect_handle(self, node):
        computation = node.children[0]
        result_type = self._node_semantic_type(node)
        if result_type is not None and self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        terminal = self._emit_effectful_terminal_handle(node)
        if terminal is not None:
            return terminal
        if computation.type == ASTType.CLASS_MEMBER_ACCESS:
            staged = self._emit_cps_method_argument_handle(node)
            if staged is not None:
                return staged
        if computation.type not in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS} or len(node.children) < 2:
            return self._emit_effectful_literal_handle(node) or self._emit_composed_handle(node)
        if self._runtime_cps_signature(computation) is None:
            return self._emit_omitted_default_handle(node) or self._emit_composed_handle(node)
        enclosing = getattr(self, "_current_effect_signature", None)
        if isinstance(enclosing, FunctionType) and enclosing.effects - {"Blocking"}:
            covered = {
                (clause.metadata.get("resolved_effect", clause.value[0]), clause.value[1])
                for clause in node.children[1:]
            }
            for name in enclosing.effects - {"Blocking"}:
                effect = self._effect_symbol(name)
                if isinstance(effect, EffectSymbol) and any(
                    (name, operation) not in covered for operation in effect.operations
                ):
                    if self._cps_managed_result_type(result_type):
                        return self._emit_recursive_managed_handle(node, propagate_unmatched=True)
                    if not self._cps_runtime_result_type(result_type):
                        return None
                    return self._emit_recursive_runtime_handle(node, propagate_unmatched=True)
        if result_type == NONE:
            if self._runtime_cps_may_suspend(computation):
                recursive = self._emit_recursive_runtime_handle(node)
                if recursive is not None:
                    return recursive
            void = self._emit_none_runtime_handle(node)
            if void is not None:
                return void
            return self._emit_none_runtime_or_done(node, computation)
        clause_propagates = any(self._cps_clause_has_outer_perform(clause, result_type) for clause in node.children[1:])
        if result_type == STRING:
            recursive = self._emit_recursive_managed_handle(node, propagate_clause=clause_propagates)
            if recursive is not None:
                return recursive
            if len(node.children) > 2:
                return None
            managed = self._emit_managed_runtime_handle(node)
            if managed is not None:
                return managed
            if self._runtime_cps_may_suspend(computation):
                return None
            return self._emit_done_effect_handle(node)
        if self._cps_managed_result_type(result_type):
            recursive = self._emit_recursive_managed_handle(node, propagate_clause=clause_propagates)
            if recursive is not None:
                return recursive
            managed = self._emit_managed_runtime_handle(node)
            if managed is not None:
                return managed
            return None if self._runtime_cps_may_suspend(computation) else self._emit_done_effect_handle(node)
        if self._llvm_type(result_type) != ir.IntType(32):
            return (
                self._emit_recursive_runtime_handle(
                    node,
                    propagate_clause=clause_propagates,
                )
                if self._cps_runtime_result_type(result_type)
                else None
            )
        if any(self._cps_clause_forwards_perform(clause) for clause in node.children[1:]):
            return self._emit_recursive_runtime_handle(node, propagate_clause=True)
        recursive = (
            self._emit_recursive_runtime_handle(node, propagate_clause=clause_propagates)
            if clause_propagates or self._runtime_cps_may_suspend(computation)
            else None
        )
        if recursive is not None:
            return recursive
        if len(node.children) != 2:
            if any(len(clause.children) > 1 for clause in node.children[1:]):
                return self._emit_recursive_runtime_handle(node)
            return self._emit_multi_clause_runtime_handle(node)
        clause = node.children[1]
        if not clause.children:
            return None
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
        if operation_signature is None or operation_signature[1] not in {INT32, BOOL}:
            return None
        if clause.value[2]:
            if operation_signature[0] != (INT32,) * len(clause.value[2]):
                return None
        for statement in clause.children:
            action = statement
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                action = statement.children[0]
            elif statement.type == ASTType.RETURN_STATEMENT and statement.children:
                action = statement.children[0]
            if action.type == ASTType.RESUME_EXPRESSION:
                if not self._handle_computation_is_pure(action.children[0]) or self._llvm_type(
                    self._node_semantic_type(action.children[0])
                ) != self._llvm_type(operation_signature[1]):
                    return None
            elif action.type == ASTType.ABORT_EXPRESSION:
                if not self._handle_computation_is_pure(action.children[0]):
                    return None
            elif statement.type == ASTType.CALL_EXPRESSION and self._handle_computation_is_pure(statement):
                continue
            elif self._cps_class_field_assignment_is_pure(statement):
                continue
            elif statement.type != ASTType.RETURN_STATEMENT or not self._handle_computation_is_pure(action):
                return None
        pointer = ir.IntType(8).as_pointer()
        step = self._emit_expression(computation)
        if step.type != self._effect_outcome_type(result_type):
            return None
        done = self._builder.function.append_basic_block("effect_done")
        suspended = self._builder.function.append_basic_block("effect_suspended")
        match = self._builder.function.append_basic_block("effect_match")
        merge = self._builder.function.append_basic_block("effect_result")
        slot = self._entry_alloca(ir.IntType(32), "effect_result")
        tag = self._builder.extract_value(step, 0)
        self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)), done, suspended)
        self._builder.position_at_end(done)
        self._builder.store(self._builder.extract_value(step, 1), slot)
        self._builder.branch(merge)
        self._builder.position_at_end(suspended)
        failure = self._builder.function.append_basic_block("effect_unhandled")
        pending = self._builder.function.append_basic_block("effect_pending")
        self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), pending, failure)
        self._builder.position_at_end(pending)
        request = self._builder.extract_value(step, 2)
        request_type = ir.LiteralStructType((pointer, pointer, *[ir.IntType(32) for _ in clause.value[2]]))
        payload = self._builder.bitcast(request, request_type.as_pointer())
        operation = self._builder.load(
            self._builder.gep(payload, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)))
        )
        strcmp = self.module.globals.get("strcmp") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
        )
        expected = self._effect_operation_name(
            str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1])
        )
        matches = self._builder.icmp_signed(
            "==", self._builder.call(strcmp, (operation, expected)), ir.Constant(ir.IntType(32), 0)
        )
        self._builder.cbranch(matches, match, failure)
        self._builder.position_at_end(match)
        callback = self._builder.load(
            self._builder.gep(payload, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)))
        )
        clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
        )
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        self._locals = dict(previous_locals)
        self._local_semantic_types = dict(previous_types)
        try:
            for index, name in enumerate(clause.value[2]):
                argument = self._builder.load(
                    self._builder.gep(payload, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2 + index)))
                )
                local = self._entry_alloca(argument.type, name)
                self._builder.store(argument, local)
                self._locals[name] = local
                self._local_semantic_types[name] = INT32
            callback_type = ir.FunctionType(
                self._effect_outcome_type(result_type), (pointer, self._llvm_type(operation_signature[1]))
            )

            def resume_with(argument):
                copied = self._builder.call(clone, (request,))
                value = self._emit_expression(argument)
                resumed = self._builder.call(
                    self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value)
                )
                self._builder.call(release, (copied,))
                if len(clause.children) == 1 and operation_signature[1] == INT32:
                    current_slot = self._entry_alloca(resumed.type, "effect.current_step")
                    self._builder.store(resumed, current_slot)
                    loop = self._builder.function.append_basic_block("effect_resume_loop")
                    pending = self._builder.function.append_basic_block("effect_resume_pending")
                    done = self._builder.function.append_basic_block("effect_resume_done")
                    self._builder.branch(loop)
                    self._builder.position_at_end(loop)
                    current = self._builder.load(current_slot)
                    current_tag = self._builder.extract_value(current, 0)
                    self._builder.cbranch(
                        self._builder.icmp_unsigned("==", current_tag, ir.Constant(ir.IntType(8), 0)), done, pending
                    )
                    self._builder.position_at_end(pending)
                    active = self._builder.function.append_basic_block("effect_resume_active")
                    self._builder.cbranch(
                        self._builder.icmp_unsigned("==", current_tag, ir.Constant(ir.IntType(8), 1)), active, failure
                    )
                    self._builder.position_at_end(active)
                    next_request = self._builder.extract_value(current, 2)
                    next_payload = self._builder.bitcast(next_request, request_type.as_pointer())
                    next_operation = self._builder.load(
                        self._builder.gep(
                            next_payload, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0))
                        )
                    )
                    same = self._builder.icmp_signed(
                        "==", self._builder.call(strcmp, (next_operation, expected)), ir.Constant(ir.IntType(32), 0)
                    )
                    next_match = self._builder.function.append_basic_block("effect_resume_match")
                    self._builder.cbranch(same, next_match, failure)
                    self._builder.position_at_end(next_match)
                    next_callback = self._builder.load(
                        self._builder.gep(
                            next_payload, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1))
                        )
                    )
                    next_copy = self._builder.call(clone, (next_request,))
                    next_step = self._builder.call(
                        self._builder.bitcast(next_callback, callback_type.as_pointer()), (next_copy, value)
                    )
                    self._builder.call(release, (next_copy,))
                    self._builder.call(release, (next_request,))
                    self._builder.store(next_step, current_slot)
                    self._builder.branch(loop)
                    self._builder.position_at_end(done)
                    return self._builder.extract_value(current, 1)
                completed = self._builder.icmp_unsigned(
                    "==", self._builder.extract_value(resumed, 0), ir.Constant(ir.IntType(8), 0)
                )
                success = self._builder.function.append_basic_block("effect_resumed")
                self._builder.cbranch(completed, success, failure)
                self._builder.position_at_end(success)
                return self._builder.extract_value(resumed, 1)

            for statement in clause.children:
                if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    result = resume_with(statement.children[0].children[0])
                    local = self._entry_alloca(result.type, statement.value.name)
                    self._builder.store(result, local)
                    self._locals[statement.value.name] = local
                    self._local_semantic_types[statement.value.name] = result_type
                elif statement.type == ASTType.CALL_EXPRESSION:
                    self._emit_expression(statement)
                elif self._cps_class_field_assignment_is_pure(statement):
                    self._emit_assignment(statement)
                else:
                    action = statement.children[0] if statement.type == ASTType.RETURN_STATEMENT else statement
                    result = (
                        resume_with(action.children[0])
                        if action.type == ASTType.RESUME_EXPRESSION
                        else self._emit_expression(action.children[0])
                        if action.type == ASTType.ABORT_EXPRESSION
                        else self._emit_expression(action)
                    )
                    self._builder.store(result, slot)
            self._builder.call(release, (request,))
        finally:
            self._locals = previous_locals
            self._local_semantic_types = previous_types
        self._builder.branch(merge)
        self._builder.position_at_end(failure)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(merge)
        return self._builder.load(slot)

    def _effect_operation_name(self, effect, operation):
        data = bytearray(f"{effect}.{operation}\0".encode())
        constant = ir.GlobalVariable(
            self.module, ir.ArrayType(ir.IntType(8), len(data)), name=f".sigil.effect.name.{len(self.module.globals)}"
        )
        constant.linkage = "private"
        constant.global_constant = True
        constant.initializer = ir.Constant(constant.type.pointee, data)
        zero = ir.Constant(ir.IntType(32), 0)
        return self._builder.gep(constant, (zero, zero), inbounds=True)

    def _effect_step_request(
        self, perform, callback, *captures, arguments=(), argument_types=(), capture_types=(), cleanup=()
    ):
        pointer = ir.IntType(8).as_pointer()
        fields = (pointer, pointer, *[argument.type for argument in arguments], *[capture.type for capture in captures])
        request_type = ir.LiteralStructType(fields)
        source = self._entry_alloca(request_type, "effect.request")
        effect = perform.metadata.get("resolved_effect", perform.value[0])
        operation = self._effect_operation_name(str(effect), str(perform.value[1]))
        request = ir.Constant(request_type, None)
        for index, value in enumerate((operation, self._builder.bitcast(callback, pointer), *arguments, *captures)):
            request = self._builder.insert_value(request, value, index)
        self._builder.store(request, source)
        action_type = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
        retain = release = ir.Constant(action_type, None)
        argument_types = argument_types or (None,) * len(arguments)
        capture_types = capture_types or (None,) * len(captures)
        if self._cps_frame_has_managed_values((*argument_types, *capture_types)):
            fields = (
                (operation, None),
                (callback, None),
                *zip(arguments, argument_types, strict=True),
                *zip(captures, capture_types, strict=True),
            )
            name = f".sigil.effect.request.{len(self.module.globals)}"
            retain = self._emit_effect_frame_callback(request_type, fields, f"{name}.retain", retain=True)
            release = self._emit_effect_frame_callback(request_type, fields, f"{name}.release", retain=False)
            if cleanup:
                release = self._emit_managed_frame_cleanup(release, cleanup, name)
        elif cleanup:
            release = self._emit_runtime_cleanup_callback(cleanup)
        allocator = self.module.globals.get("sigil_effect_frame_new") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(64), action_type, action_type)),
            name="sigil_effect_frame_new",
        )
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(request_type.as_pointer(), None), (ir.Constant(ir.IntType(32), 1),)),
            ir.IntType(64),
        )
        return self._builder.call(
            allocator,
            (
                self._builder.bitcast(source, pointer),
                size,
                retain,
                release,
            ),
        )

    def _emit_sequential_effect_entry(self, node, function, signature):
        if len(node.children) != 3 or node.value.params:
            return False
        first, second, returned = node.children
        if (
            first.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or second.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or returned.type != ASTType.RETURN_STATEMENT
            or not returned.children
            or signature.returns != self._node_semantic_type(returned.children[0])
        ):
            return False
        first_op, second_op = first.children[0], second.children[0]
        expression = returned.children[0]
        if (
            first_op.type != ASTType.PERFORM_EXPRESSION
            or second_op.type != ASTType.PERFORM_EXPRESSION
            or first_op.children
            or second_op.children
            or expression.type != ASTType.BINARY_EXPRESSION
            or expression.value != "+"
            or [child.value for child in expression.children] != [first.value.name, second.value.name]
            or any(child.type != ASTType.IDENTIFIER for child in expression.children)
            or any(self._llvm_type(self._node_semantic_type(op)) != ir.IntType(32) for op in (first_op, second_op))
        ):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(signature.returns)
        callback_type = ir.FunctionType(outcome_type, (pointer, ir.IntType(32)))
        saved_builder = getattr(self, "_builder", None)
        try:
            second_callback = ir.Function(self.module, callback_type, name=f"{function.name}.second.resume")
            second_callback.linkage = "private"
            self._builder = ir.IRBuilder(second_callback.append_basic_block("entry"))
            request_type = ir.LiteralStructType((pointer, pointer, ir.IntType(32)))
            frame = self._builder.bitcast(second_callback.args[0], request_type.as_pointer())
            captured = self._builder.load(
                self._builder.gep(frame, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)))
            )
            result = self._checked_integer_operation("+", captured, second_callback.args[1])
            done = self._builder.insert_value(ir.Constant(outcome_type, None), result, 1)
            self._builder.ret(done)

            first_callback = ir.Function(self.module, callback_type, name=f"{function.name}.first.resume")
            first_callback.linkage = "private"
            self._builder = ir.IRBuilder(first_callback.append_basic_block("entry"))
            request = self._effect_step_request(second_op, second_callback, first_callback.args[1])
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))

            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            request = self._effect_step_request(first_op, first_callback)
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))
        finally:
            self._builder = saved_builder
        return True

    def _emit_scalar_expression_entry(self, node, function, signature, cleanup=(), argument_offset=1):
        if (
            len(node.children) != 1
            or node.children[0].type != ASTType.RETURN_STATEMENT
            or self._llvm_type(signature.returns) != ir.IntType(32)
            or any(
                parameter != INT32
                and not self._supported_managed_effect_type(parameter)
                and not isinstance(parameter, ClassType)
                for parameter in signature.parameters
            )
        ):
            return False
        expression = node.children[0].children[0]
        performs = [child for child in self._nodes(expression) if child.type == ASTType.PERFORM_EXPRESSION]
        if len(performs) != 1:
            return False
        perform = performs[0]
        names = [parameter.name for parameter in node.value.params]
        if (
            self._llvm_type(self._node_semantic_type(perform)) != ir.IntType(32)
            or any(argument.type != ASTType.IDENTIFIER or argument.value not in names for argument in perform.children)
            or any(
                child.type in {ASTType.HANDLE_EXPRESSION, ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
                or child.type == ASTType.CALL_EXPRESSION
                and not self._handle_computation_is_pure(child)
                for child in self._nodes(expression)
            )
        ):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(signature.returns)
        callback_type = ir.FunctionType(outcome_type, (pointer, ir.IntType(32)))
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        self._locals, self._local_semantic_types = {}, {}
        try:
            callback = ir.Function(self.module, callback_type, name=f"{function.name}.effect.resume")
            callback.linkage = "private"
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            frame_type = ir.LiteralStructType(
                (
                    pointer,
                    pointer,
                    *[self._llvm_type(self._node_semantic_type(argument)) for argument in perform.children],
                    *[self._llvm_type(parameter) for parameter in signature.parameters],
                )
            )
            frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
            for index, (name, parameter_type) in enumerate(zip(names, signature.parameters, strict=True)):
                self._locals[name] = self._builder.gep(
                    frame,
                    (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2 + len(perform.children) + index)),
                )
                self._local_semantic_types[name] = parameter_type
            previous_perform = getattr(self, "_active_effect_node", None)
            previous_value = getattr(self, "_active_effect_value", None)
            self._active_effect_node = perform
            self._active_effect_value = callback.args[1]
            try:
                value = self._emit_expression(expression)
            finally:
                self._active_effect_node = previous_perform
                self._active_effect_value = previous_value
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), value, 1))

            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            arguments = tuple(
                function.args[argument_offset + names.index(argument.value)] for argument in perform.children
            )
            request = self._effect_step_request(
                perform,
                callback,
                *function.args[argument_offset:],
                arguments=arguments,
                argument_types=tuple(self._node_semantic_type(argument) for argument in perform.children),
                capture_types=signature.parameters,
                cleanup=cleanup,
            )
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        return True

    def _emit_simple_effect_entry(self, node, function, signature):
        if self._emit_linear_cps_entry(node, function, signature):
            return True
        if self._emit_none_effect_entry(node, function, signature):
            return True
        if self._emit_managed_template_entry(node, function, signature):
            return True
        if len(node.children) == 1 and node.children[0].type == ASTType.TRY_STATEMENT:
            protected = node.children[0]
            if (
                len(protected.value) == 1
                and protected.value[0].type == ASTType.RETURN_STATEMENT
                and len(protected.children) == 1
                and protected.children[0].type == ASTType.FINALLY_CLAUSE
                and not node.value.params
            ):
                cleanup = protected.children[0].children
                if all(
                    statement.type == ASTType.CALL_EXPRESSION
                    and self._handle_computation_is_pure(statement)
                    and not any(child.type == ASTType.IDENTIFIER for child in self._nodes(statement))
                    for statement in cleanup
                ):
                    source = ASTNode(ASTType.FUNCTION_DECLARATION, node.value, protected.value, node.token)
                    return self._emit_scalar_expression_entry(source, function, signature, cleanup=cleanup)
        if self._emit_managed_effect_entry(node, function, signature):
            return True
        if self._emit_scalar_expression_entry(node, function, signature):
            return True
        if self._emit_sequential_effect_entry(node, function, signature):
            return True
        return False

    def _recursive_effect_shape(self, source):
        if (
            len(source.children) != 1
            or source.children[0].type != ASTType.CONDITIONAL_STATEMENT
            or len(source.value.params) not in {1, 2}
        ):
            return None
        branches = source.children[0].children
        if (
            len(branches) != 2
            or branches[0].type != ASTType.IF_STATEMENT
            or branches[1].type != ASTType.ELSE_STATEMENT
            or any(
                len(branch.children) != 1 or branch.children[0].type != ASTType.RETURN_STATEMENT for branch in branches
            )
            or any(not branch.children[0].children for branch in branches)
            or not self._handle_computation_is_pure(branches[0].value)
        ):
            return None
        recursive = branches[0].children[0].children[0]
        increment = None
        if recursive.type == ASTType.BINARY_EXPRESSION and recursive.value == "+":
            if recursive.children[1].type != ASTType.INTEGER_LITERAL and not (
                recursive.children[1].type == ASTType.IDENTIFIER
                and recursive.children[1].value == source.value.params[-1].name
            ):
                return None
            increment = recursive.children[1]
            recursive = recursive.children[0]
        base_expression = branches[1].children[0].children[0]
        performed = base_expression
        if len(source.value.params) == 2:
            if (
                base_expression.type != ASTType.BINARY_EXPRESSION
                or base_expression.value != "+"
                or base_expression.children[1].type != ASTType.CALL_EXPRESSION
                or base_expression.children[1].value != "len"
                or len(base_expression.children[1].children) != 1
                or base_expression.children[1].children[0].type != ASTType.IDENTIFIER
                or base_expression.children[1].children[0].value != source.value.params[0].name
            ):
                return None
            performed = base_expression.children[0]
        if (
            recursive.type != ASTType.CALL_EXPRESSION
            or self._effect_source(recursive) is not source
            or len(recursive.children) != len(source.value.params)
            or performed.type != ASTType.PERFORM_EXPRESSION
            or performed.children
        ):
            return None
        if len(source.value.params) == 2 and (
            recursive.children[0].type != ASTType.IDENTIFIER
            or recursive.children[0].value != source.value.params[0].name
        ):
            return None
        argument = recursive.children[-1]
        if (
            argument.type != ASTType.BINARY_EXPRESSION
            or argument.value != "-"
            or argument.children[0].type != ASTType.IDENTIFIER
            or argument.children[0].value != source.value.params[-1].name
            or argument.children[1].type != ASTType.INTEGER_LITERAL
        ):
            return None
        return branches[0].value, tuple(recursive.children), performed, increment, base_expression

    def _emit_suspended_function_handle(self, node: ASTNode, source: ASTNode):
        recursive = self._recursive_effect_shape(source)
        if recursive is None:
            return super()._emit_suspended_function_handle(node, source)
        returned = ASTNode(ASTType.RETURN_STATEMENT, children=[recursive[4]], token=source.token)
        suspended = ASTNode(ASTType.FUNCTION_DECLARATION, source.value, [returned], source.token)
        suspended.metadata["cps_effect_source"] = source
        return super()._emit_suspended_function_handle(node, suspended)

    def _emit_recursive_parent_callbacks(self, name, payload_type, callback_type):
        pointer = ir.IntType(8).as_pointer()
        action_type = ir.FunctionType(ir.VoidType(), (pointer,))
        clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
        )
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        zero = ir.Constant(ir.IntType(32), 0)

        retain_fn = ir.Function(self.module, action_type, name=f"{name}.parent.retain")
        release_fn = ir.Function(self.module, action_type, name=f"{name}.parent.release")
        resume_fn = ir.Function(self.module, callback_type.pointee, name=f"{name}.parent.resume")
        for function in (retain_fn, release_fn, resume_fn):
            function.linkage = "private"

        previous_builder = self._builder
        try:
            self._builder = ir.IRBuilder(retain_fn.append_basic_block("entry"))
            parent = self._builder.bitcast(retain_fn.args[0], payload_type.as_pointer())
            child_slot = self._builder.gep(parent, (zero, zero), inbounds=True)
            self._emit_cps_frame_actions([(self._builder.load(child_slot), child_slot, CLONE)])
            self._builder.ret_void()

            self._builder = ir.IRBuilder(release_fn.append_basic_block("entry"))
            parent = self._builder.bitcast(release_fn.args[0], payload_type.as_pointer())
            child_slot = self._builder.gep(parent, (zero, zero), inbounds=True)
            self._emit_cps_frame_actions([(self._builder.load(child_slot), None, RELEASE)])
            self._builder.ret_void()

            self._builder = ir.IRBuilder(resume_fn.append_basic_block("entry"))
            cloned = self._builder.call(clone, (resume_fn.args[0],))
            parent = self._builder.bitcast(cloned, payload_type.as_pointer())
            child = self._builder.load(self._builder.gep(parent, (zero, zero), inbounds=True))
            child_resume = self._builder.load(
                self._builder.gep(parent, (zero, ir.Constant(ir.IntType(32), 1)), inbounds=True)
            )
            increment = self._builder.load(
                self._builder.gep(parent, (zero, ir.Constant(ir.IntType(32), 2)), inbounds=True)
            )
            result = self._builder.call(child_resume, (child, resume_fn.args[1]))
            self._builder.call(release, (cloned,))
            self._builder.ret(self._checked_integer_operation("+", result, increment))
        finally:
            self._builder = previous_builder
        return retain_fn, release_fn, resume_fn

    def _emit_recursive_parent_step(self, child_step, increment_node, return_type, callback_type, name):
        pointer = ir.IntType(8).as_pointer()
        payload_type = ir.LiteralStructType((pointer, callback_type, return_type))
        retain_fn, release_fn, resume_fn = self._emit_recursive_parent_callbacks(name, payload_type, callback_type)
        parent = self._entry_alloca(payload_type, "effect.parent.source")
        zero = ir.Constant(ir.IntType(32), 0)
        child = self._builder.extract_value(child_step, 0)
        callback = self._builder.extract_value(child_step, 1)
        increment = self._emit_expression(increment_node)
        for index, value in enumerate((child, callback, increment)):
            field = self._builder.gep(parent, (zero, ir.Constant(ir.IntType(32), index)), inbounds=True)
            self._builder.store(value, field)
        new = self.module.globals.get("sigil_effect_frame_new") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(64), retain_fn.type, release_fn.type)),
            name="sigil_effect_frame_new",
        )
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(payload_type.as_pointer(), None), (ir.Constant(ir.IntType(32), 1),)),
            ir.IntType(64),
        )
        payload = self._builder.call(new, (self._builder.bitcast(parent, pointer), size, retain_fn, release_fn))
        release = self.module.globals.get("sigil_effect_frame_release")
        self._builder.call(release, (child,))
        result = ir.Constant(child_step.type, None)
        result = self._builder.insert_value(result, payload, 0)
        return self._builder.insert_value(result, resume_fn, 1)

    def _make_effect_continuation(self, node, source, expression, perform, frame, binding, suffix, cleanup):
        origin = source.metadata.get("cps_effect_source", source)
        recursive = self._recursive_effect_shape(origin) if origin is not source else None
        scalar_step = (
            binding is None
            and len(source.children) == 1
            and source.children[0].type == ASTType.RETURN_STATEMENT
            and source.children[0].children[0] is expression
            and isinstance(self._llvm_type(self._node_semantic_type(node)), ir.IntType)
            and (
                expression is perform
                or expression.type == ASTType.BINARY_EXPRESSION
                and expression.children[0] is perform
                and (
                    expression.children[1].type == ASTType.INTEGER_LITERAL
                    or expression.children[1].type == ASTType.IDENTIFIER
                    and expression.children[1].value in frame
                )
            )
        )
        string_step = (
            binding is not None
            and len(source.children) == 2
            and source.children[0] is binding
            and source.children[1].type == ASTType.RETURN_STATEMENT
            and source.children[1].children[0] is expression
            and expression.type == ASTType.STRING_TEMPLATE
            and self._node_semantic_type(node) == STRING
            and all(
                child.type == ASTType.STRING_LITERAL
                or child.type == ASTType.IDENTIFIER
                and (child.value in frame or child.value == binding.value.name)
                for child in expression.children
            )
        )
        conditional_step = (
            origin is not source
            and len(origin.children) == 1
            and origin.children[0].type == ASTType.CONDITIONAL_STATEMENT
            and len(source.children) == 1
            and source.children[0].type == ASTType.RETURN_STATEMENT
            and source.children[0].children[0] is expression
            and expression.type == ASTType.TERNARY_EXPRESSION
            and expression.children[0] is perform
            and isinstance(self._llvm_type(self._node_semantic_type(node)), ir.IntType)
        )
        if (
            suffix
            or cleanup
            or perform.children
            or not any(candidate is origin for candidate in self._ast.get("body", ()))
            or id(origin) in self._decorator_chains
            or not isinstance(self._llvm_type(self._node_semantic_type(perform)), ir.IntType)
            or not (scalar_step or string_step or conditional_step or recursive is not None)
        ):
            return super()._make_effect_continuation(node, source, expression, perform, frame, binding, suffix, cleanup)
        signature = self._analysis["symbols"][source.value.name].type
        if len(frame) != len(source.value.params) or any(
            not isinstance(self._llvm_type(parameter), ir.IntType)
            and not (string_step and parameter == STRING)
            and not (recursive is not None and self._supported_managed_effect_type(parameter))
            for parameter in signature.parameters
        ):
            return super()._make_effect_continuation(node, source, expression, perform, frame, binding, suffix, cleanup)

        pointer = ir.IntType(8).as_pointer()
        result_type = self._llvm_type(self._node_semantic_type(node))
        operation_type = self._llvm_type(self._node_semantic_type(perform))
        if recursive is not None and result_type != operation_type:
            return super()._make_effect_continuation(node, source, expression, perform, frame, binding, suffix, cleanup)
        callback_type = ir.FunctionType(result_type, (pointer, operation_type)).as_pointer()
        step_type = ir.LiteralStructType((pointer, callback_type))
        symbol = self._analysis["symbols"][source.value.name]
        name = f"{symbol.codegen_name or source.value.name}.__sigil.effect.step"
        function = self.module.globals.get(name)
        if not isinstance(function, ir.Function):
            function = ir.Function(
                self.module,
                ir.FunctionType(step_type, (pointer, *[self._llvm_type(param) for param in signature.parameters])),
                name=name,
            )
            function.linkage = "private"
        frame_type = ir.LiteralStructType([self._llvm_type(param) for param in signature.parameters])
        if not function.blocks:
            previous_builder = self._builder
            previous_locals = self._locals
            previous_types = self._local_semantic_types
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            try:
                captures = {
                    parameter.name: (argument, semantic_type)
                    for parameter, argument, semantic_type in zip(
                        source.value.params, function.args[1:], signature.parameters, strict=True
                    )
                }
                if recursive is not None:
                    self._locals = {}
                    self._local_semantic_types = {}
                    for parameter, argument, semantic_type in zip(
                        source.value.params, function.args[1:], signature.parameters, strict=True
                    ):
                        slot = self._entry_alloca(argument.type, f"{parameter.name}.effect.step")
                        self._builder.store(argument, slot)
                        self._locals[parameter.name] = slot
                        self._local_semantic_types[parameter.name] = semantic_type
                    condition = self._emit_expression(recursive[0])
                    recurse_block = function.append_basic_block("effect_recurse")
                    suspend_block = function.append_basic_block("effect_suspend")
                    self._builder.cbranch(condition, recurse_block, suspend_block)
                    self._builder.position_at_end(recurse_block)
                    next_values = tuple(
                        self._emit_expression(argument, semantic_type)
                        for argument, semantic_type in zip(recursive[1], signature.parameters, strict=True)
                    )
                    child_step = self._builder.call(function, (function.args[0], *next_values))
                    if recursive[3] is not None:
                        child_step = self._emit_recursive_parent_step(
                            child_step, recursive[3], result_type, callback_type, name
                        )
                    self._builder.ret(child_step)
                    self._builder.position_at_end(suspend_block)
                heap_frame = self._emit_effect_heap_frame(captures)
                callback = self._emit_effect_resume_function(
                    node, expression, perform, captures, binding, suffix, cleanup, heap_frame
                )
                if callback is None:
                    raise self._error("Effect step is missing a continuation")
                step = ir.Constant(step_type, None)
                step = self._builder.insert_value(
                    step, heap_frame[0] if heap_frame is not None else ir.Constant(pointer, None), 0
                )
                step = self._builder.insert_value(step, callback, 1)
                self._builder.ret(step)
            finally:
                self._builder = previous_builder
                self._locals = previous_locals
                self._local_semantic_types = previous_types

        arguments = (ir.Constant(pointer, None), *(frame[parameter.name][0] for parameter in source.value.params))
        step = self._builder.call(function, arguments, name="effect_step")
        heap_frame = (self._builder.extract_value(step, 0), frame_type) if frame else None
        return heap_frame, self._builder.extract_value(step, 1)
