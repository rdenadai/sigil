"""Bind the arguments of `print` that suspend."""

from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class PrintCPSCodegenMixin:
    def _cps_stage_print(self, statement, position):
        if (
            statement.type == ASTType.CALL_EXPRESSION
            and statement.value == "print"
            and len(statement.children) > 1
            and statement.metadata.get("builtin_spread_arguments") is not None
            and not self._handle_computation_is_pure(statement)
        ):
            stages, arguments = [], []
            for index, argument in enumerate(statement.children):
                source = argument.children[0] if argument.type == ASTType.SPREAD_EXPRESSION else argument
                kind = self._node_semantic_type(source)
                name = f".sigil.effect.print.{position}.{index}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=source.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [source])
                for item in (identifier, binding):
                    self._cps_surface_type(item, kind)
                staged = self._cps_normalize_statement(binding, f"{position}.{index}")
                stages.extend(staged or [binding])
                if argument.type == ASTType.SPREAD_EXPRESSION:
                    rewritten = ASTNode(
                        argument.type, argument.value, [identifier], argument.token, dict(argument.metadata)
                    )
                    self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(
                        argument
                    )
                    self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(
                        argument
                    )
                    arguments.append(rewritten)
                else:
                    arguments.append(identifier)
            printed = ASTNode(statement.type, statement.value, arguments, statement.token, dict(statement.metadata))
            self._cps_surface_type(printed, self._node_semantic_type(statement))
            return [*stages, printed]
        if (
            statement.type == ASTType.CALL_EXPRESSION
            and statement.value == "print"
            and len(statement.children) == 1
            and not self._handle_computation_is_pure(statement.children[0])
        ):
            argument = statement.children[0]
            performed = argument.children[0] if argument.type == ASTType.SPREAD_EXPRESSION else argument
            kind = self._node_semantic_type(performed)
            if self._cps_supported_operation_result(kind):
                name = f".sigil.effect.print.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (identifier, binding):
                    self._cps_surface_type(item, kind)
                if argument.type == ASTType.SPREAD_EXPRESSION:
                    printed_argument = ASTNode(
                        argument.type, argument.value, [identifier], argument.token, dict(argument.metadata)
                    )
                    self._synthetic_node_types[self._keep_synthetic_node(printed_argument)] = self._node_semantic_type(
                        argument
                    )
                    self._analysis["node_types"][self._keep_synthetic_node(printed_argument)] = (
                        self._node_semantic_type(argument)
                    )
                else:
                    printed_argument = identifier
                printed = ASTNode(
                    statement.type, statement.value, [printed_argument], statement.token, dict(statement.metadata)
                )
                self._cps_surface_type(printed, self._node_semantic_type(statement))
                staged = self._cps_normalize_statement(binding, position)
                return [*(staged or [binding]), printed]
        return None
