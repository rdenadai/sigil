"""Select operands to stage before a suspension."""

from src.analyzer.expressions.comparisons import SPECIAL_COMPARISONS
from src.analyzer.types import BOOL, COMPLEX, NONE, STRING, FunctionType, MatrixType, ResultType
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

    def _cps_normalize_call_statement(self, statement, position):
        """Bind the arguments of a call statement up to its last impure one, such as `values.append(perform E.op())`.

        The call may end a member chain such as `entry.value.append(...)`; the receiver chain is kept as is.
        The staged arguments run before the chain is read, so a handler that reassigns a field of the chain
        makes the call reach the new value.
        """
        chain, call = [], statement
        while call.type == ASTType.CLASS_MEMBER_ACCESS and len(call.children) == 1:
            chain.append(call)
            call = call.children[0]
        # A chain that starts with a call, such as `m.get('k', []).append(...)`, keeps that call as its receiver.
        receiver = chain[0].metadata.get("junction_receiver_expression") if chain else None
        if (
            call.type != ASTType.CALL_EXPRESSION
            or any(isinstance(access.metadata.get("junction_receiver_expression"), ASTNode) for access in chain[1:])
            or any(argument.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for argument in call.children)
        ):
            return None
        impure = [
            index for index, argument in enumerate(call.children) if not self._handle_computation_is_pure(argument)
        ]
        if not impure:
            return self._cps_stage_field_receiver(chain, call, position)
        # A staged receiver call runs after every argument, so the arguments after the last impure one are bound too.
        last = len(call.children) - 1 if isinstance(receiver, ASTNode) else impure[-1]
        stages, arguments = [], []
        for index, argument in enumerate(call.children):
            if index > last or argument.type in {ASTType.INTEGER_LITERAL, ASTType.BOOLEAN_LITERAL}:
                arguments.append(argument)
                continue
            kind = self._node_semantic_type(argument)
            if not self._cps_supported_operation_result(kind):
                return None
            name = f".sigil.effect.argument.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument], argument.token)
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
            stages.extend(self._cps_stage_binding(binding, f"{position}.argument.{index}"))
            arguments.append(identifier)
        if isinstance(receiver, ASTNode):
            # The receiver call runs once, after the arguments, like the rest of the chain.
            stages.extend(self._cps_stage_receiver(receiver, position))
        rebuilt = ASTNode(call.type, call.value, arguments, call.token, dict(call.metadata))
        bound = call.metadata.get("bound_arguments")
        if bound is not None:
            replacements = dict(zip(map(id, call.children), arguments, strict=True))
            rebuilt.metadata["bound_arguments"] = [replacements.get(id(item), item) for item in bound]
        typed = [(rebuilt, call)]
        copies = {id(call): rebuilt}
        for access in reversed(chain):
            metadata = dict(access.metadata)
            value = access.value
            if isinstance(receiver, ASTNode) and access is chain[0]:
                value = f".sigil.effect.receiver.{position}"
                for key in ("junction_receiver_expression", "resolved_receiver_symbol", "scalar_temporary_receiver"):
                    metadata.pop(key, None)
            # A module variable chain emits the member it names here, which must be the staged copy.
            target = metadata.get("module_value_access")
            if target is not None and id(target) in copies:
                metadata["module_value_access"] = copies[id(target)]
            rebuilt = ASTNode(access.type, value, [rebuilt], access.token, metadata)
            copies[id(access)] = rebuilt
            typed.append((rebuilt, access))
        for node, source in typed:
            self._synthetic_node_types[self._keep_synthetic_node(node)] = self._node_semantic_type(source)
            self._analysis["node_types"][self._keep_synthetic_node(node)] = self._node_semantic_type(source)
        chain, call = [], rebuilt
        while call.type == ASTType.CLASS_MEMBER_ACCESS:
            chain.append(call)
            call = call.children[0]
        # Read after the arguments, which may change a field of the chain.
        return [*stages, *(self._cps_stage_field_receiver(chain, call, position) or [rebuilt])]

    def _cps_stage_field_receiver(self, chain, call, position):
        """Bind the field chain an effectful method call ends, such as `shelf.bag.add('x')`, to a local first.

        The lowering resolves an effectful method on a local receiver; the field reads run before the call, as
        they do without effects.
        """
        receiver_type = call.metadata.get("receiver_type")
        if (
            len(chain) < 2
            or receiver_type is None
            or any(
                key in access.metadata
                for access in chain
                for key in (
                    "junction_receiver_expression",
                    "module_value_access",
                    "module_member_call",
                    "module_class_static_call",
                )
            )
            or not self._analyzed_member_effects(chain[-1])
        ):
            return None
        if self._type_substitutions:
            receiver_type = self._substitute_type(receiver_type, self._type_substitutions)
        last = chain[-1]
        metadata = {
            key: value for key, value in last.metadata.items() if key not in {"receiver_type", "receiver_symbol"}
        }
        prefix = ASTNode(last.type, last.value, [], last.token, metadata)
        typed = [prefix]
        for access in reversed(chain[:-1]):
            prefix = ASTNode(access.type, access.value, [prefix], access.token, dict(access.metadata))
            typed.append(prefix)
        name = f".sigil.effect.receiver.{position}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [prefix], prefix.token)
        typed.append(binding)
        for node in typed:
            self._synthetic_node_types[self._keep_synthetic_node(node)] = receiver_type
            self._analysis["node_types"][self._keep_synthetic_node(node)] = receiver_type
        member = ASTNode(ASTType.CLASS_MEMBER_ACCESS, name, [call], chain[0].token)
        self._synthetic_node_types[self._keep_synthetic_node(member)] = self._node_semantic_type(chain[0])
        self._analysis["node_types"][self._keep_synthetic_node(member)] = self._node_semantic_type(chain[0])
        return [binding, member]

    def _cps_stage_receiver(self, receiver, position):
        """Bind the receiver expression of a member chain to the local the rebuilt chain reads."""
        name = f".sigil.effect.receiver.{position}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [receiver], receiver.token)
        kind = self._node_semantic_type(receiver)
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = kind
        self._analysis["node_types"][self._keep_synthetic_node(binding)] = kind
        return self._cps_stage_binding(binding, f"{position}.receiver")

    def _cps_normalize_chain_value(self, statement, expression, position):
        """Stage the arguments of a call that ends a member chain, such as `entry.value.contains(perform E.op())`."""
        if (
            expression.type != ASTType.CLASS_MEMBER_ACCESS
            or len(expression.children) != 1
            or expression.children[0].type != ASTType.CLASS_MEMBER_ACCESS
        ):
            return None
        staged = self._cps_normalize_call_statement(expression, f"{position}.chain")
        if staged is None:
            return None
        *stages, member = staged
        children = (
            [statement.children[0], member]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            else [member, *statement.children[1:]]
        )
        rewritten = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        return [*stages, *(self._cps_normalize_statement(rewritten, f"{position}.chained") or [rewritten])]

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
            ASTType.MATRIX_LITERAL,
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
                fields = self._record_field_types.get(self._record_layout_name(self._record_literal_type(expression)))
                if fields is not None and supplied != set(fields):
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
            symbol = expression.metadata.get("resolved_symbol")
            signature = expression.metadata.get("specialized_signature") or getattr(symbol, "type", None)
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
        if not isinstance(result_type, MatrixType) and (not self._cps_scalar_type(result_type) or result_type == NONE):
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
        comparisons = {"==", "!=", "<", ">", "<=", ">="} | SPECIAL_COMPARISONS
        if (
            expression.type == ASTType.LOGICAL_EXPRESSION
            and len(expression.children) == 2
            and result_type == BOOL
            and isinstance(expression.value, str)
            and expression.value.lower() in comparisons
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
