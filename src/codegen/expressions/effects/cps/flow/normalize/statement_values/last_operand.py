"""Bind the last operand that suspends, and the operands before it."""

from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class LastOperandCPSCodegenMixin:
    def _cps_stage_last_operand(self, statement, expression, position):
        target = expression
        wrappers = []
        operands = self._cps_normalized_operands(target)
        while (
            operands is None
            and target.type in {ASTType.BINARY_EXPRESSION, ASTType.LOGICAL_EXPRESSION}
            and len(target.children) == 2
            and self._handle_computation_is_pure(target.children[1])
        ):
            wrappers.append(target)
            target = target.children[0]
            operands = self._cps_normalized_operands(target)
        if operands is None:
            return None
        prefixes, performed, suffix = operands
        direct = self._cps_direct_operand(performed)
        # A method call such as `self.one()` holds its arguments in the call below the member access.
        method = performed.type == ASTType.CLASS_MEMBER_ACCESS and performed.children
        arguments = performed.children[0].children if method else performed.children
        if (
            not self._cps_supported_operation_result(self._node_semantic_type(performed))
            or not direct
            and self._cps_normalized_operands(performed) is None
            and not self._cps_embedded_conditional(performed)
            or any(not self._handle_computation_is_pure(argument) for argument in suffix)
            or direct
            # The first child of a `handle` is the computation it runs, not an argument.
            and performed.type != ASTType.HANDLE_EXPRESSION
            and not self._cps_embedded_conditional(performed)
            and any(not self._handle_computation_is_pure(argument) for argument in arguments)
        ):
            return None
        bindings = []
        identifiers = []
        for index, prefix in enumerate(prefixes):
            spread = (
                prefix
                if target.type in {ASTType.LIST_LITERAL, ASTType.CALL_EXPRESSION, ASTType.RECORD_LITERAL}
                and prefix.type == ASTType.SPREAD_EXPRESSION
                else None
            )
            if spread is not None:
                if target.type == ASTType.LIST_LITERAL:
                    prefix = ASTNode(ASTType.LIST_LITERAL, children=[spread], token=spread.token)
                    self._cps_surface_type(prefix, self._node_semantic_type(target))
                else:
                    prefix = spread.children[0]
            kind = self._node_semantic_type(prefix)
            name = f".sigil.effect.prefix.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=prefix.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [prefix], prefix.token)
            for item in (identifier, binding):
                self._cps_surface_type(item, kind)
            if self._cps_normalized_prefix(prefix):
                bindings.append(binding)
            else:
                nested = self._cps_normalize_statement(binding, f"{position}.prefix.{index}")
                if nested is None:
                    return None
                bindings.extend(nested)
            if spread is not None:
                identifier = ASTNode(
                    ASTType.SPREAD_EXPRESSION, spread.value, [identifier], spread.token, dict(spread.metadata)
                )
                self._cps_surface_type(identifier, kind)
            identifiers.append(identifier)
        resumed_name = f".sigil.effect.resumed.{position}"
        resumed = ASTNode(ASTType.IDENTIFIER, resumed_name, token=performed.token)
        suspended = ASTNode(
            ASTType.VARIABLE_DECLARATION, ASTDeclaration(resumed_name, None), [performed], performed.token
        )
        for item in (resumed, suspended):
            self._cps_surface_type(item, self._node_semantic_type(performed))
        if direct:
            bindings.append(suspended)
        else:
            nested = self._cps_normalize_statement(suspended, f"{position}.resumed")
            if nested is None:
                return None
            bindings.extend(nested)
        if (
            target.type in {ASTType.LIST_LITERAL, ASTType.RECORD_LITERAL, ASTType.CALL_EXPRESSION}
            and (original_operand := target.children[len(prefixes)]).type == ASTType.SPREAD_EXPRESSION
        ):
            spread = ASTNode(
                original_operand.type,
                original_operand.value,
                [resumed],
                original_operand.token,
                dict(original_operand.metadata),
            )
            self._cps_surface_type(spread, self._node_semantic_type(original_operand))
            resumed = spread
        operands = [*identifiers, resumed, *suffix]
        metadata = dict(target.metadata)
        if target.type == ASTType.RECORD_LITERAL:
            metadata["cps_pure_record"] = True
            operands = [
                ASTNode(child.type, child.value, [operand], child.token, dict(child.metadata))
                if child.type in {ASTType.RECORD_FIELD, ASTType.NAMED_ARGUMENT}
                else operand
                for child, operand in zip(target.children, operands, strict=True)
            ]
        if target.type == ASTType.CALL_EXPRESSION and metadata.get("bound_arguments") is not None:
            bound = list(metadata["bound_arguments"])
            indices = metadata.get("bound_argument_source_indices", range(len(operands)))
            offset = 0
            for original, operand in zip(target.children, operands, strict=True):
                if original.type == ASTType.SPREAD_EXPRESSION:
                    offset += len(self._node_semantic_type(original).elements)
                else:
                    bound[indices[offset]] = operand
                    offset += 1
            metadata["bound_arguments"] = bound
            operands = [
                ASTNode(child.type, child.value, [operand], child.token, dict(child.metadata))
                if child.type == ASTType.NAMED_ARGUMENT
                else operand
                for child, operand in zip(target.children, operands, strict=True)
            ]
        returned_expression = ASTNode(
            target.type,
            target.value,
            operands,
            target.token,
            metadata,
        )
        self._cps_surface_type(returned_expression, self._node_semantic_type(target))
        for wrapper in reversed(wrappers):
            returned_expression = ASTNode(
                wrapper.type,
                wrapper.value,
                [returned_expression, wrapper.children[1]],
                wrapper.token,
                dict(wrapper.metadata),
            )
            self._synthetic_node_types[self._keep_synthetic_node(returned_expression)] = self._node_semantic_type(
                wrapper
            )
            self._analysis["node_types"][self._keep_synthetic_node(returned_expression)] = self._node_semantic_type(
                wrapper
            )
        rewritten = (
            returned_expression
            if statement.type == ASTType.PERFORM_EXPRESSION
            else ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], returned_expression]
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                else [returned_expression, statement.children[1]]
                if statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
                else [returned_expression],
                statement.token,
                dict(statement.metadata),
            )
        )
        if statement.type not in {ASTType.RETURN_STATEMENT, ASTType.ASSIGNMENT_EXPRESSION, ASTType.PERFORM_EXPRESSION}:
            self._cps_surface_type(rewritten, self._node_semantic_type(statement))
        return [*bindings, rewritten]
