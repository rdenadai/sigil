"""Select operands to stage before a suspension."""

from src.analyzer.expressions.comparisons import SPECIAL_COMPARISONS
from src.analyzer.types import BOOL, COMPLEX, NONE, STRING, FunctionType, JunctionType, MatrixType, ResultType
from src.lexer.token import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .statements import StatementCPSCodegenMixin


class OperandCPSCodegenMixin(StatementCPSCodegenMixin):
    def _cps_normalized_prefix(self, node):
        if self._cps_safe_perform(node) is not None:
            return True
        if (
            node.type == ASTType.COALESCE_EXPRESSION
            and self._handle_computation_is_pure(node.children[0])
            and self._cps_coalesce_fallback_supported(node.children[1])
        ):
            return True
        if node.type == ASTType.CALL_EXPRESSION and any(
            not self._handle_computation_is_pure(argument) for argument in node.children
        ):
            return False
        if self._handle_computation_is_pure(node):
            return True
        performed = self._cps_performed_expression(node)
        return (
            performed is not None
            and all(self._handle_computation_is_pure(argument) for argument in performed.children)
            or self._cps_effectful_call(node) is not None
        )

    def _cps_direct_operand(self, operand):
        """Whether one binding holds the operand; `perform E.op() * 2` in `1 + perform E.op() * 2` needs its own."""
        return self._cps_normalized_prefix(operand) and not (
            operand.type in {ASTType.BINARY_EXPRESSION, ASTType.LOGICAL_EXPRESSION}
            and self._cps_normalized_operands(operand) is not None
        )

    def _cps_normalize_rest(self, statement, position):
        """Normalize a statement, or what a stage before it left of one, including a call that is all of it."""
        stages = self._cps_normalize_statement(statement, position)
        if stages is None and statement.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
            return self._cps_normalize_call_statement(statement, position)
        return stages

    def _cps_normalize_call_statement(self, statement, position):
        """Bind the arguments of a call statement up to its last impure one, such as `values.append(perform E.op())`."""
        call = statement
        if call.type == ASTType.CLASS_MEMBER_ACCESS and len(call.children) == 1:
            call = call.children[0]
        if call.type != ASTType.CALL_EXPRESSION:
            return None
        impure = [
            index for index, argument in enumerate(call.children) if not self._handle_computation_is_pure(argument)
        ]
        if not impure:
            return None
        stages, arguments, replacements = [], [], {}
        for index, written in enumerate(call.children):
            wrapped = written.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}
            argument = written.children[0] if wrapped else written
            if index > impure[-1] or argument.type in {ASTType.INTEGER_LITERAL, ASTType.BOOLEAN_LITERAL}:
                arguments.append(written)
                continue
            kind = self._node_semantic_type(argument)
            if not self._cps_supported_operation_result(kind):
                return None
            name = f".sigil.effect.argument.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument], argument.token)
            for item in (identifier, binding):
                self._cps_surface_type(item, kind)
            stages.extend(self._cps_stage_binding(binding, f"{position}.argument.{index}"))
            replacements[id(argument)] = identifier
            arguments.append(self._cps_rebuild(written, children=[identifier]) if wrapped else identifier)
        rebuilt = self._cps_rebuild(call, children=arguments)
        bound = call.metadata.get("bound_arguments")
        if bound is not None:
            rebuilt.metadata["bound_arguments"] = [replacements.get(id(item), item) for item in bound]
        return [*stages, rebuilt if call is statement else self._cps_rebuild(statement, children=[rebuilt])]

    def _cps_normalized_operands(self, expression):
        result_type = self._node_semantic_type(expression)
        receiver = expression.metadata.get("junction_receiver_expression")
        if expression.type == ASTType.TRY_EXPRESSION:
            return self._cps_unary_operands(expression)
        if (
            expression.type == ASTType.CLASS_MEMBER_ACCESS
            and isinstance(receiver, ASTNode)
            and not self._handle_computation_is_pure(receiver)
        ):
            return [], receiver, []
        if expression.metadata.get("implicit_conversion") and not self._handle_computation_is_pure(
            expression.children[0]
        ):
            return [], expression.children[0], []
        if (
            expression.type == ASTType.CALL_EXPRESSION
            and expression.value in {"Ok", "Err"}
            and isinstance(result_type, ResultType)
            and len(expression.children) == 1
            and (
                expression.children[0].type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(expression.children[0]) is not None
                or self._cps_normalized_operands(expression.children[0]) is not None
                or self._cps_embedded_conditional(expression.children[0])
            )
        ):
            return [], expression.children[0], []
        if expression.type == ASTType.CAST_EXPRESSION and result_type == COMPLEX:
            for index in reversed(range(len(expression.children))):
                child = expression.children[index]
                if (
                    child.type == ASTType.PERFORM_EXPRESSION
                    or self._cps_normalized_operands(child) is not None
                    or self._cps_effectful_call(child) is not None
                    or self._cps_embedded_conditional(child)
                ):
                    return expression.children[:index], child, expression.children[index + 1 :]
        if expression.type == ASTType.PERFORM_EXPRESSION and self._cps_supported_operation_result(result_type):
            performed = [
                index
                for index, argument in enumerate(expression.children)
                if argument.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(argument) is not None
                or self._cps_normalized_operands(argument) is not None
                or self._cps_embedded_conditional(argument)
            ]
            if performed:
                index = performed[-1]
                return expression.children[:index], expression.children[index], expression.children[index + 1 :]
        if expression.type in {
            ASTType.LIST_LITERAL,
            ASTType.TUPLE_LITERAL,
            ASTType.ARRAY_LITERAL,
            ASTType.INDEX_EXPRESSION,
            ASTType.JUNCTION_LITERAL,
            ASTType.MATRIX_LITERAL,
            ASTType.RANGE_EXPRESSION,
            ASTType.SET_LITERAL,
        } and self._cps_supported_operation_result(result_type):
            children = [
                child.children[0] if child.type == ASTType.SPREAD_EXPRESSION else child for child in expression.children
            ]
            performed = [
                index
                for index, child in enumerate(children)
                if child.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(child) is not None
                or self._cps_normalized_operands(child) is not None
                or self._cps_embedded_conditional(child)
            ]
            if performed:
                index = performed[-1]
                return expression.children[:index], children[index], expression.children[index + 1 :]
        if expression.type == ASTType.RECORD_LITERAL and self._cps_supported_operation_result(result_type):
            if not any(child.type == ASTType.SPREAD_EXPRESSION for child in expression.children):
                supplied = {str(child.value) for child in expression.children}
                # A generic template has no layout of its own; its specializations are checked when emitted.
                layout = self._record_layout_name(self._record_literal_type(expression))
                fields = self._record_field_types.get(layout, ())
                defaults = [self._record_defaults[layout].get(field) for field in fields if field not in supplied]
                if any(default is not None and not self._handle_computation_is_pure(default) for default in defaults):
                    return None
            children = [
                child.children[0]
                if child.type in {ASTType.RECORD_FIELD, ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}
                else child
                for child in expression.children
            ]
            performed = [
                index
                for index, child in enumerate(children)
                if child.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(child) is not None
                or self._cps_normalized_operands(child) is not None
                or self._cps_embedded_conditional(child)
            ]
            if performed:
                index = performed[-1]
                operands = [
                    original if original.type == ASTType.SPREAD_EXPRESSION else child
                    for original, child in zip(expression.children, children, strict=True)
                ]
                return operands[:index], children[index], operands[index + 1 :]
        if expression.type == ASTType.CALL_EXPRESSION and self._cps_supported_operation_result(result_type):
            signature = self._called_signature(expression)
            if not isinstance(signature, FunctionType) or any(
                omitted and effects - {"Blocking"}
                for omitted, effects in zip(
                    expression.metadata.get("bound_argument_defaults", ()), signature.default_effects, strict=False
                )
            ):
                return None
            children = [
                child.children[0] if child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} else child
                for child in expression.children
            ]
            performed = [
                index
                for index, child in enumerate(children)
                if child.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(child) is not None
                or self._cps_normalized_operands(child) is not None
                or self._cps_performed_expression(child) is not None
                or self._cps_embedded_conditional(child)
            ]
            if performed:
                index = performed[-1]
                operands = [
                    original if original.type == ASTType.SPREAD_EXPRESSION else child
                    for original, child in zip(expression.children, children, strict=True)
                ]
                return operands[:index], children[index], operands[index + 1 :]
        if expression.type == ASTType.UNARY_EXPRESSION and result_type == COMPLEX:
            return self._cps_unary_operands(expression)
        if expression.type == ASTType.CAST_EXPRESSION and result_type == STRING:
            return self._cps_unary_operands(expression)
        if not isinstance(result_type, (JunctionType, MatrixType)) and (
            not self._cps_scalar_type(result_type) or result_type == NONE
        ):
            return None
        if expression.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
            return self._cps_chained_operands(expression)
        if expression.type in {ASTType.CAST_EXPRESSION, ASTType.UNARY_EXPRESSION}:
            return self._cps_unary_operands(expression)
        if expression.type == ASTType.BINARY_EXPRESSION and len(expression.children) == 2:
            operator = (
                expression.value[1]
                if isinstance(expression.value, list) and len(expression.value) == 3
                else expression.value
            )
            if (
                result_type != BOOL
                and isinstance(operator, str)
                and operator in {"+", "-", "*", "/", "//", "%", "&", "|", "^", "<<", ">>", "**"}
            ):
                if (
                    expression.children[1].type == ASTType.PERFORM_EXPRESSION
                    or self._cps_effectful_call(expression.children[1]) is not None
                    or self._cps_normalized_operands(expression.children[1]) is not None
                    or self._cps_embedded_conditional(expression.children[1])
                ):
                    return expression.children[:1], expression.children[1], expression.children[2:]
                left = expression.children[0]
                if self._handle_computation_is_pure(expression.children[1]) and (
                    left.type == ASTType.PERFORM_EXPRESSION
                    or self._cps_effectful_call(left) is not None
                    or self._cps_normalized_operands(left) is not None
                    or self._cps_embedded_conditional(left)
                ):
                    return [], left, expression.children[1:]
        distributed = isinstance(result_type, JunctionType)
        comparisons = {"==", "!=", "<", ">", "<=", ">="} | SPECIAL_COMPARISONS
        if (
            expression.type == ASTType.LOGICAL_EXPRESSION
            and len(expression.children) == 2
            and (result_type == BOOL or distributed)
            and isinstance(expression.value, str)
            and (distributed or expression.value.lower() in comparisons)
        ):
            if (
                expression.children[1].type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(expression.children[1]) is not None
                or self._cps_normalized_operands(expression.children[1]) is not None
                or self._cps_embedded_conditional(expression.children[1])
            ):
                return expression.children[:1], expression.children[1], expression.children[2:]
            if self._handle_computation_is_pure(expression.children[1]) and (
                expression.children[0].type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(expression.children[0]) is not None
                or self._cps_normalized_operands(expression.children[0]) is not None
                or self._cps_embedded_conditional(expression.children[0])
            ):
                return [], expression.children[0], expression.children[1:]
        return None

    def _cps_embedded_conditional(self, expression):
        if self._cps_safe_perform(expression) is not None:
            return True
        if expression.type == ASTType.MATCH_EXPRESSION and isinstance(expression.value, ASTNode):
            return not self._handle_computation_is_pure(expression.value) or any(
                not self._handle_computation_is_pure(arm.children[-1])
                or len(arm.children) == 3
                and not self._handle_computation_is_pure(arm.children[1])
                for arm in expression.children
            )
        if (
            expression.type == ASTType.LOGICAL_EXPRESSION
            and expression.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(expression.children) == 2
            and not self._cps_distributes(expression)
        ):
            return any(not self._handle_computation_is_pure(child) for child in expression.children)
        return expression.type == ASTType.COALESCE_EXPRESSION and (
            self._cps_safe_perform(expression.children[0]) is not None
            or self._cps_normalized_prefix(expression)
            or not self._handle_computation_is_pure(expression.children[0])
            and (
                self._handle_computation_is_pure(expression.children[1])
                or self._cps_coalesce_fallback_supported(expression.children[1])
            )
        )
