"""Tagged continuation for operations returning None."""

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import NONE
from src.parser.schema import ASTType


class NoneCPSCodegenMixin:
    def _emit_none_clause_result(self, action):
        return ir.Constant(ir.IntType(8), 0) if action.type == ASTType.NONE_LITERAL else self._emit_expression(action)

    def _emit_none_runtime_or_done(self, node, computation):
        if self._runtime_cps_may_suspend(computation):
            return self._emit_recursive_runtime_handle(node)
        return self._emit_done_effect_handle(node)

    def _emit_none_effect_entry(self, node, function, signature):
        if signature.returns != NONE or not node.children:
            return False
        if node.children[0].type == ASTType.RETURN_STATEMENT and node.children[0].children:
            perform = node.children[0].children[0]
            suffix = [] if len(node.children) == 1 else node.children[1:]
        else:
            perform = node.children[0]
            suffix = list(node.children[1:])
        if suffix and suffix[-1].type == ASTType.RETURN_STATEMENT:
            returned = suffix.pop()
            if len(returned.children) != 1 or returned.children[0].type != ASTType.NONE_LITERAL:
                return False
        if perform.type != ASTType.PERFORM_EXPRESSION or self._node_semantic_type(perform) != NONE:
            return False
        if node.value.params:
            if (
                len(node.value.params) != 1
                or not self._supported_managed_effect_type(signature.parameters[0])
                or len(perform.children) != 1
                or perform.children[0].type != ASTType.IDENTIFIER
                or perform.children[0].value != node.value.params[0].name
            ):
                return False
        elif perform.children:
            return False
        if any(
            statement.type != ASTType.CALL_EXPRESSION
            or not self._handle_computation_is_pure(statement)
            or self._node_semantic_type(statement) != NONE
            or any(child.type == ASTType.IDENTIFIER for child in self._nodes(statement))
            for statement in suffix
        ):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(NONE)
        callback = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, ir.IntType(8))),
            name=f"{function.name}.effect.resume",
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            for statement in suffix:
                self._emit_expression(statement)
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), callback.args[1], 1))
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            arguments = (function.args[1],) if perform.children else ()
            operation = self._effect_symbol(str(perform.metadata.get("resolved_effect", perform.value[0])))
            argument_types = operation.operations[perform.value[1]][0] if arguments else ()
            if arguments and arguments[0].type != self._llvm_type(argument_types[0]):
                arguments = (
                    self._coerce_option_payload(arguments[0], argument_types[0], source_type=signature.parameters[0]),
                )
            request = self._effect_step_request(perform, callback, arguments=arguments, argument_types=argument_types)
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))
        finally:
            self._builder = saved_builder
        return True

    def _emit_none_runtime_handle(self, node):
        if len(node.children) != 2:
            return None
        clause = node.children[1]
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
        if operation is None or operation[1] != NONE or not clause.children:
            return None
        parameter_type = operation[0][0] if len(operation[0]) == 1 else None
        if operation[0] and not self._supported_managed_effect_type(parameter_type):
            return None
        if clause.value[2] and not self._cps_operation_bindings_match(clause, parameter_type):
            return None
        for statement in clause.children:
            action = (
                statement.children[0]
                if statement.type == ASTType.RETURN_STATEMENT and statement.children
                else statement
            )
            if action.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}:
                if action.children[0].type != ASTType.NONE_LITERAL:
                    return None
            elif statement.type == ASTType.RETURN_STATEMENT and action.type == ASTType.NONE_LITERAL:
                continue
            elif statement.type == ASTType.CALL_EXPRESSION and self._handle_computation_is_pure(statement):
                continue
            else:
                return None
        step = self._emit_expression(node.children[0])
        outcome_type = self._effect_outcome_type(NONE)
        if step.type != outcome_type:
            return None
        pointer = ir.IntType(8).as_pointer()
        function = self._builder.function
        done = function.append_basic_block("effect_none_done")
        pending = function.append_basic_block("effect_none_pending")
        matched = function.append_basic_block("effect_none_match")
        invalid = function.append_basic_block("effect_none_invalid")
        merge = function.append_basic_block("effect_none_merge")
        tag = self._builder.extract_value(step, 0)
        complete = self._builder.or_(
            self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)),
            self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)),
        )
        self._builder.cbranch(complete, done, pending)
        self._builder.position_at_end(done)
        self._builder.branch(merge)
        self._builder.position_at_end(pending)
        active = function.append_basic_block("effect_none_active")
        self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), active, invalid)
        self._builder.position_at_end(active)
        request = self._builder.extract_value(step, 2)
        payload = self._builder.bitcast(
            request, ir.LiteralStructType((pointer, pointer, *[pointer for _ in clause.value[2]])).as_pointer()
        )
        zero = ir.Constant(ir.IntType(32), 0)
        name = self._builder.load(self._builder.gep(payload, (zero, zero)))
        strcmp = self.module.globals.get("strcmp") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
        )
        expected = self._effect_operation_name(
            str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1])
        )
        same = self._builder.icmp_signed("==", self._builder.call(strcmp, (name, expected)), zero)
        self._builder.cbranch(same, matched, invalid)
        self._builder.position_at_end(matched)
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
        )
        callback = self._builder.load(self._builder.gep(payload, (zero, ir.Constant(ir.IntType(32), 1))))
        callback_type = ir.FunctionType(outcome_type, (pointer, ir.IntType(8)))
        saved_locals = self._locals
        saved_types = self._local_semantic_types
        self._locals = dict(saved_locals)
        self._local_semantic_types = dict(saved_types)
        if clause.value[2]:
            self._cps_bind_operation_arguments(request, clause, parameter_type)
        for statement in clause.children:
            action = (
                statement.children[0]
                if statement.type == ASTType.RETURN_STATEMENT and statement.children
                else statement
            )
            if action.type == ASTType.RESUME_EXPRESSION:
                copied = self._builder.call(clone, (request,))
                resumed = self._builder.call(
                    self._builder.bitcast(callback, callback_type.as_pointer()), (copied, ir.Constant(ir.IntType(8), 0))
                )
                self._builder.call(release, (copied,))
                resumed_done = function.append_basic_block("effect_none_resumed")
                self._builder.cbranch(
                    self._builder.icmp_unsigned(
                        "==", self._builder.extract_value(resumed, 0), ir.Constant(ir.IntType(8), 0)
                    ),
                    resumed_done,
                    invalid,
                )
                self._builder.position_at_end(resumed_done)
            elif statement.type == ASTType.CALL_EXPRESSION:
                self._emit_expression(statement)
            if statement.type in {ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION}:
                break
        self._builder.call(release, (request,))
        self._locals = saved_locals
        self._local_semantic_types = saved_types
        self._builder.branch(merge)
        self._builder.position_at_end(invalid)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(merge)
        return ir.Constant(ir.IntType(8), 0)
