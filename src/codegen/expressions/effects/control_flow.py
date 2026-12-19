"""Conditional control-flow lowering for handled effects."""

from llvmlite import ir

from src.analyzer.types import BOOL, INT32
from src.parser.schema import ASTNode, ASTType


class EffectConditionalCodegenMixin:
    def _emit_recursive_cps_entry(self, node, function, signature):
        if (
            len(node.children) != 1
            or node.children[0].type != ASTType.CONDITIONAL_STATEMENT
            or len(node.value.params) != 1
            or signature.parameters != (INT32,)
            or signature.returns != INT32
        ):
            return False
        branches = node.children[0].children
        if (
            len(branches) != 2
            or branches[0].type != ASTType.IF_STATEMENT
            or branches[1].type != ASTType.ELSE_STATEMENT
            or not self._handle_computation_is_pure(branches[0].value)
            or self._node_semantic_type(branches[0].value) != BOOL
            or any(
                len(branch.children) != 1
                or branch.children[0].type != ASTType.RETURN_STATEMENT
                or not branch.children[0].children
                for branch in branches
            )
        ):
            return False
        recursive = branches[0].children[0].children[0]
        call = recursive.children[0] if recursive.type == ASTType.BINARY_EXPRESSION else recursive
        perform = branches[1].children[0].children[0]
        if (
            call.type != ASTType.CALL_EXPRESSION
            or self._effect_source(call) is not node
            or len(call.children) != 1
            or not self._handle_computation_is_pure(call.children[0])
            or recursive is not call
            and (recursive.value != "+" or recursive.children[1].type != ASTType.INTEGER_LITERAL)
            or perform.type != ASTType.PERFORM_EXPRESSION
            or perform.children
            or self._node_semantic_type(perform) != INT32
        ):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(INT32)
        callback = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, ir.IntType(32))),
            name=f"{function.name}.effect.resume",
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        self._locals, self._local_semantic_types = {}, {}
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), callback.args[1], 1))

            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            parameter = self._entry_alloca(ir.IntType(32), node.value.params[0].name)
            self._builder.store(function.args[1], parameter)
            self._locals[node.value.params[0].name] = parameter
            self._local_semantic_types[node.value.params[0].name] = INT32
            condition = self._emit_expression(branches[0].value)
            again = function.append_basic_block("effect_recurse")
            base = function.append_basic_block("effect_base")
            self._builder.cbranch(condition, again, base)
            self._builder.position_at_end(again)
            self._builder.ret(self._emit_expression(recursive))
            self._builder.position_at_end(base)
            request = self._effect_step_request(perform, callback)
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        return True

    def _emit_if_cps_entry(self, node, function, signature):
        if (
            len(node.children) != 1
            or node.children[0].type != ASTType.CONDITIONAL_STATEMENT
            or len(node.value.params) != 1
            or signature.parameters != (BOOL,)
            or self._llvm_type(signature.returns) != ir.IntType(32)
        ):
            return False
        branches = node.children[0].children
        if (
            len(branches) != 2
            or branches[0].type != ASTType.IF_STATEMENT
            or branches[1].type != ASTType.ELSE_STATEMENT
            or not self._handle_computation_is_pure(branches[0].value)
            or self._node_semantic_type(branches[0].value) != BOOL
            or any(
                child.type == ASTType.IDENTIFIER and child.value != node.value.params[0].name
                for child in self._nodes(branches[0].value)
            )
            or any(
                len(branch.children) != 1
                or branch.children[0].type != ASTType.RETURN_STATEMENT
                or not branch.children[0].children
                for branch in branches
            )
        ):
            return False
        returned = [branch.children[0].children[0] for branch in branches]
        operations = []
        for expression in returned:
            performed = expression.children[0] if expression.type == ASTType.BINARY_EXPRESSION else expression
            if performed.type == ASTType.PERFORM_EXPRESSION:
                if (
                    performed.children
                    or self._node_semantic_type(performed) != signature.returns
                    or expression is not performed
                    and (
                        expression.value not in {"+", "-", "*"}
                        or expression.children[1].type != ASTType.INTEGER_LITERAL
                    )
                ):
                    return False
                operations.append(performed)
            elif (
                not self._handle_computation_is_pure(expression)
                or self._node_semantic_type(expression) != signature.returns
            ):
                return False
            else:
                operations.append(None)
        if all(operation is None for operation in operations):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(signature.returns)
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        self._locals, self._local_semantic_types = {}, {}
        try:
            callbacks = []
            for index, (expression, performed) in enumerate(zip(returned, operations, strict=True)):
                if performed is None:
                    callbacks.append(None)
                    continue
                callback = ir.Function(
                    self.module,
                    ir.FunctionType(outcome_type, (pointer, ir.IntType(32))),
                    name=f"{function.name}.effect.resume.{index}",
                )
                callback.linkage = "private"
                self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
                value = callback.args[1]
                if expression is not performed:
                    operand = self._emit_expression(expression.children[1])
                    value = self._checked_integer_operation(expression.value, value, operand)
                self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), value, 1))
                callbacks.append(callback)

            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            argument = self._entry_alloca(ir.IntType(1), node.value.params[0].name)
            self._builder.store(function.args[1], argument)
            self._locals[node.value.params[0].name] = argument
            self._local_semantic_types[node.value.params[0].name] = BOOL
            condition = self._emit_expression(branches[0].value)
            taken = function.append_basic_block("effect_taken")
            skipped = function.append_basic_block("effect_skipped")
            self._builder.cbranch(condition, taken, skipped)
            for block, expression, performed, callback in zip(
                (taken, skipped), returned, operations, callbacks, strict=True
            ):
                self._builder.position_at_end(block)
                if performed is None:
                    self._builder.ret(
                        self._builder.insert_value(
                            ir.Constant(outcome_type, None), self._emit_expression(expression), 1
                        )
                    )
                else:
                    request = self._effect_step_request(performed, callback)
                    suspended = self._builder.insert_value(
                        ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0
                    )
                    self._builder.ret(self._builder.insert_value(suspended, request, 2))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        return True

    def _emit_conditional_cps_entry(self, node, function, signature):
        if (
            len(node.children) != 2
            or node.value.params
            or self._llvm_type(signature.returns) != ir.IntType(32)
            or node.children[0].type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or node.children[1].type != ASTType.CONDITIONAL_STATEMENT
        ):
            return False
        binding, conditional = node.children
        perform = binding.children[0]
        if perform.type != ASTType.PERFORM_EXPRESSION or perform.children or self._node_semantic_type(perform) != BOOL:
            return False
        expression = self._pure_conditional_return(conditional, signature.returns)
        if (
            expression is None
            or expression.children[0].type != ASTType.IDENTIFIER
            or expression.children[0].value != binding.value.name
        ):
            return False
        then = expression.children[1]
        next_perform = then.children[0] if then.type == ASTType.BINARY_EXPRESSION else then
        if next_perform.type == ASTType.PERFORM_EXPRESSION and (
            next_perform.children
            or self._llvm_type(self._node_semantic_type(next_perform)) != ir.IntType(32)
            or not self._handle_computation_is_pure(expression.children[2])
            or then is not next_perform
            and (then.value not in {"+", "-", "*"} or then.children[1].type != ASTType.INTEGER_LITERAL)
        ):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(signature.returns)
        callback = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, ir.IntType(1))),
            name=f"{function.name}.effect.resume",
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            if next_perform.type == ASTType.PERFORM_EXPRESSION:
                next_callback = ir.Function(
                    self.module,
                    ir.FunctionType(outcome_type, (pointer, ir.IntType(32))),
                    name=f"{function.name}.next.resume",
                )
                next_callback.linkage = "private"
                self._builder = ir.IRBuilder(next_callback.append_basic_block("entry"))
                resumed = next_callback.args[1]
                if then is not next_perform:
                    operand = self._emit_expression(then.children[1])
                    resumed = self._checked_integer_operation(then.value, resumed, operand)
                self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), resumed, 1))
                self._builder = ir.IRBuilder(callback.blocks[0])
            slot = self._entry_alloca(ir.IntType(1), binding.value.name)
            self._builder.store(callback.args[1], slot)
            self._locals[binding.value.name] = slot
            self._local_semantic_types[binding.value.name] = BOOL
            if next_perform.type == ASTType.PERFORM_EXPRESSION:
                condition = self._emit_expression(expression.children[0])
                yes = callback.append_basic_block("perform_branch")
                no = callback.append_basic_block("pure_branch")
                self._builder.cbranch(condition, yes, no)
                self._builder.position_at_end(yes)
                nested = self._effect_step_request(next_perform, next_callback)
                suspended = self._builder.insert_value(
                    ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0
                )
                self._builder.ret(self._builder.insert_value(suspended, nested, 2))
                self._builder.position_at_end(no)
                value = self._emit_expression(expression.children[2])
            else:
                value = self._emit_expression(expression)
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), value, 1))
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            request = self._effect_step_request(perform, callback)
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        return True

    def _pure_conditional_return(self, conditional: ASTNode, result_type) -> ASTNode | None:
        branches = conditional.children

        def supported_return(expression: ASTNode) -> bool:
            return (
                self._handle_computation_is_pure(expression)
                or expression.type == ASTType.PERFORM_EXPRESSION
                or expression.type == ASTType.BINARY_EXPRESSION
                and expression.children[0].type == ASTType.PERFORM_EXPRESSION
                and self._handle_computation_is_pure(expression.children[1])
            )

        if (
            len(branches) != 2
            or branches[0].type != ASTType.IF_STATEMENT
            or branches[1].type != ASTType.ELSE_STATEMENT
            or not self._handle_computation_is_pure(branches[0].value)
            or any(
                len(branch.children) != 1
                or branch.children[0].type != ASTType.RETURN_STATEMENT
                or not branch.children[0].children
                or not supported_return(branch.children[0].children[0])
                for branch in branches
            )
        ):
            return None
        expression = ASTNode(
            ASTType.TERNARY_EXPRESSION,
            children=[
                branches[0].value,
                branches[0].children[0].children[0],
                branches[1].children[0].children[0],
            ],
            token=conditional.token,
        )
        self._synthetic_node_types[self._keep_synthetic_node(expression)] = result_type  # type: ignore[attr-defined]
        return expression

    def _emit_conditional_branch(self, node: ASTNode, source: ASTNode, branch: ASTNode):
        if len(branch.children) == 1 and branch.children[0].type == ASTType.RETURN_STATEMENT:
            expression = branch.children[0].children[0]
            if self._handle_computation_is_pure(expression):
                return self._emit_expression(expression, self._node_semantic_type(node))
        taken = ASTNode(
            type=ASTType.FUNCTION_DECLARATION,
            value=source.value,
            children=branch.children,
            token=source.token,
        )
        if not self._function_has_perform(taken):
            raise self._error("Continuation lowering requires a pure return or a performed operation in each branch")
        return self._emit_suspended_function_handle(node, taken)

    def _effectful_condition_expression(self, node: ASTNode, conditional: ASTNode) -> ASTNode | None:
        branches = conditional.children
        result_type = self._node_semantic_type(node)
        if len(branches) != 2 or branches[0].type != ASTType.IF_STATEMENT or branches[1].type != ASTType.ELSE_STATEMENT:
            return None
        condition = self._inline_suspended_return_calls(branches[0].value)
        supported_condition = condition.type == ASTType.PERFORM_EXPRESSION or (
            condition.type == ASTType.LOGICAL_EXPRESSION
            and condition.value in {"==", "!="}
            and len(condition.children) == 2
            and condition.children[0].type == ASTType.PERFORM_EXPRESSION
            and condition.children[1].type == ASTType.BOOLEAN_LITERAL
        )
        if (
            not supported_condition
            or (
                not isinstance(self._llvm_type(result_type), ir.IntType)
                and not self._supported_managed_effect_type(result_type)
            )
            or any(
                len(branch.children) != 1
                or branch.children[0].type != ASTType.RETURN_STATEMENT
                or not branch.children[0].children
                or not self._handle_computation_is_pure(branch.children[0].children[0])
                for branch in branches
            )
        ):
            return None
        expression = ASTNode(
            ASTType.TERNARY_EXPRESSION,
            children=[condition, branches[0].children[0].children[0], branches[1].children[0].children[0]],
            token=branches[0].token,
        )
        self._synthetic_node_types[self._keep_synthetic_node(expression)] = result_type  # type: ignore[attr-defined]
        return expression

    def _emit_conditional_effect_handle(self, node: ASTNode, source: ASTNode):
        branches = source.children[0].children
        computation = node.children[0]
        result_type = self._node_semantic_type(node)
        expression = self._effectful_condition_expression(node, source.children[0])
        if expression is not None:
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[expression], token=source.token)
            suspended = ASTNode(ASTType.FUNCTION_DECLARATION, source.value, [returned], source.token)
            suspended.metadata["cps_effect_source"] = source
            return self._emit_suspended_function_handle(node, suspended)
        if (
            len(branches) != 2
            or branches[0].type != ASTType.IF_STATEMENT
            or branches[1].type != ASTType.ELSE_STATEMENT
            or len(computation.children) != len(source.value.params)
            or not isinstance(self._llvm_type(result_type), (ir.IntType, ir.FloatType, ir.DoubleType))
        ):
            raise self._error("Continuation lowering requires a scalar if/else computation")
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        self._locals = dict(previous_locals)
        self._local_semantic_types = dict(previous_types)
        try:
            signature = self._analysis["symbols"][source.value.name].type
            for parameter, argument, semantic_type in zip(
                source.value.params, computation.children, signature.parameters, strict=True
            ):
                if not self._handle_computation_is_pure(argument) or not isinstance(
                    self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType)
                ):
                    raise self._error("Continuation lowering requires scalar conditional arguments")
                value = self._emit_expression(argument, semantic_type)
                slot = self._entry_alloca(value.type, f"{parameter.name}.effect.condition")
                self._builder.store(value, slot)
                self._locals[parameter.name] = slot
                self._local_semantic_types[parameter.name] = semantic_type
            if not self._handle_computation_is_pure(branches[0].value):
                raise self._error("Continuation lowering requires a pure condition")
            condition = self._emit_expression(branches[0].value)
            then_block = self._builder.function.append_basic_block("effect_then")
            else_block = self._builder.function.append_basic_block("effect_else")
            merge_block = self._builder.function.append_basic_block("effect_merge")
            result_slot = self._entry_alloca(self._llvm_type(result_type), "effect.conditional.result")
            self._builder.cbranch(condition, then_block, else_block)

            self._builder.position_at_end(then_block)
            self._builder.store(self._emit_conditional_branch(node, source, branches[0]), result_slot)
            self._builder.branch(merge_block)

            self._builder.position_at_end(else_block)
            self._builder.store(self._emit_conditional_branch(node, source, branches[1]), result_slot)
            self._builder.branch(merge_block)

            self._builder.position_at_end(merge_block)
            return self._builder.load(result_slot, name="effect.conditional.value")
        finally:
            self._locals = previous_locals
            self._local_semantic_types = previous_types
