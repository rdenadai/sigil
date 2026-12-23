"""Stage effectful values within individual statements."""

from src.analyzer.types import BOOL
from src.lexer.token import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .operands import OperandCPSCodegenMixin


class StatementValueCPSCodegenMixin(OperandCPSCodegenMixin):
    def _cps_specialize_method_default(self, node, substitutions):
        copies = {}

        def clone(value, bindings):
            if isinstance(value, list):
                return [clone(item, bindings) for item in value]
            if not isinstance(value, ASTNode):
                return value
            copy_key = (id(value), tuple(sorted(bindings.items())))
            if copy_key in copies:
                return copies[copy_key]
            result = ASTNode(value.type, value.value, [], value.token, dict(value.metadata))
            copies[copy_key] = result
            result.value = clone(value.value, bindings)
            result.children = [clone(child, bindings) for child in value.children]
            nested_bindings = {
                **bindings,
                **{
                    name: self._substitute_type(kind, bindings)
                    for name, kind in value.metadata.get("default_type_substitutions", {}).items()
                },
            }
            if "bound_arguments" in result.metadata:
                result.metadata["bound_arguments"] = [
                    clone(argument, nested_bindings if omitted else bindings)
                    for argument, omitted in zip(
                        value.metadata["bound_arguments"],
                        value.metadata.get("bound_argument_defaults", [False] * len(value.metadata["bound_arguments"])),
                        strict=True,
                    )
                ]
            if "default_type_substitutions" in result.metadata:
                result.metadata["default_type_substitutions"] = {
                    name: self._substitute_type(kind, bindings)
                    for name, kind in value.metadata["default_type_substitutions"].items()
                }
            if "expanded_expression" in result.metadata:
                result.metadata["expanded_expression"] = clone(value.metadata["expanded_expression"], bindings)
            for key in ("resolved_type_arguments", "bound_argument_types"):
                if key in result.metadata:
                    result.metadata[key] = tuple(self._substitute_type(kind, bindings) for kind in result.metadata[key])
            if "specialized_signature" in result.metadata:
                result.metadata["specialized_signature"] = self._substitute_type(
                    result.metadata["specialized_signature"], bindings
                )
            kind = self._node_semantic_type(value)
            if kind is not None:
                kind = self._substitute_type(kind, bindings)
                self._synthetic_node_types[self._keep_synthetic_node(result)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(result)] = kind
            return result

        return clone(node, substitutions)

    def _cps_normalize_method_defaults(self, statement, expression, position):
        if expression.type != ASTType.CLASS_MEMBER_ACCESS or len(expression.children) != 1:
            return None
        member = expression.children[0]
        if member.type != ASTType.CALL_EXPRESSION:
            return None
        omitted = member.metadata.get("bound_argument_defaults", ())
        arguments = member.metadata.get("bound_arguments", ())
        names = member.metadata.get("bound_argument_names", ())
        kinds = member.metadata.get("bound_argument_types", ())
        indices = member.metadata.get("bound_argument_source_indices", ())
        if (
            not arguments
            or len(arguments) != len(omitted)
            or len(arguments) != len(names)
            or len(arguments) != len(kinds)
            or len(indices)
            != sum(
                len(self._node_semantic_type(child).elements) if child.type == ASTType.SPREAD_EXPRESSION else 1
                for child in member.children
            )
            or not (
                any(
                    used and not self._cps_cleanup_expression_is_synchronous(argument)
                    for argument, used in zip(arguments, omitted, strict=True)
                )
                or any(not self._handle_computation_is_pure(child) for child in member.children)
            )
        ):
            return None
        renamed = {"self": expression.value}
        identifiers = [None] * len(arguments)
        bindings = []
        source_offset = 0
        ordered = []
        for source in member.children:
            if source.type != ASTType.SPREAD_EXPRESSION:
                ordered.append((indices[source_offset], None))
                source_offset += 1
                continue
            tuple_type = self._node_semantic_type(source)
            spread_indices = indices[source_offset : source_offset + len(tuple_type.elements)]
            ordered.append((spread_indices, source.children[0]))
            source_offset += len(tuple_type.elements)
        ordered.extend((index, None) for index, used in enumerate(omitted) if used)
        for index, spread_source in ordered:
            if spread_source is not None:
                name = f".sigil.effect.method.spread.{position}.{len(bindings)}"
                reference = ASTNode(ASTType.IDENTIFIER, name, token=spread_source.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [spread_source])
                for item in (reference, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(
                        spread_source
                    )
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(
                        spread_source
                    )
                normalized = self._cps_normalize_statement(binding, name)
                bindings.extend(normalized if normalized is not None else [binding])
                projected, references = self._cps_method_spread_bindings(reference, index, kinds, name)
                for element_index, identifier in zip(index, references, strict=True):
                    identifiers[element_index] = identifier
                    renamed[names[element_index]] = identifier.value
                bindings.extend(projected)
                continue
            argument = arguments[index]
            if omitted[index]:
                argument = self._rename_parent_parameter(argument, renamed)
                substitutions = member.metadata.get("default_type_substitutions", {})
                if substitutions:
                    substitutions = {
                        name: self._substitute_type(kind, self._type_substitutions)
                        for name, kind in substitutions.items()
                    }
                    argument = self._cps_specialize_method_default(argument, substitutions)
            kind = kinds[index]
            if self._type_substitutions:
                kind = self._substitute_type(kind, self._type_substitutions)
            if not self._cps_supported_operation_result(kind):
                return None
            name = f".sigil.effect.method.default.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument], argument.token)
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
            normalized = self._cps_normalize_statement(binding, f"{position}.argument.{index}")
            bindings.extend(normalized if normalized is not None else [binding])
            identifiers[index] = identifier
            renamed[names[index]] = name
        metadata = {
            **member.metadata,
            "bound_arguments": identifiers,
            "bound_argument_defaults": [False] * len(identifiers),
            "bound_argument_source_indices": list(range(len(identifiers))),
        }
        rebound = ASTNode(member.type, member.value, identifiers, member.token, metadata)
        returned = ASTNode(expression.type, expression.value, [rebound], expression.token, dict(expression.metadata))
        for item in (rebound, returned):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
            self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
        children = (
            [statement.children[0], returned]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            else [returned, *statement.children[1:]]
        )
        rewritten = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        return [*bindings, rewritten]

    def _cps_normalize_statement(self, statement, position):
        if (
            statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
            and len(statement.children) == 2
            and (
                statement.children[0].type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(statement.children[0]) is not None
            )
        ):
            performed = statement.children[0]
            kind = self._node_semantic_type(performed)
            if self._cps_supported_operation_result(kind):
                name = f".sigil.effect.destructure.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (identifier, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                destructure = ASTNode(
                    statement.type,
                    statement.value,
                    [identifier, statement.children[1]],
                    statement.token,
                    dict(statement.metadata),
                )
                return [binding, destructure]
        if (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and len(statement.children) == 2
            and statement.children[1].type == ASTType.PERFORM_EXPRESSION
        ):
            performed = statement.children[1]
            kind = self._node_semantic_type(performed)
            if self._cps_supported_operation_result(kind):
                name = f".sigil.effect.assignment.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (identifier, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                assignment = ASTNode(
                    statement.type,
                    statement.value,
                    [statement.children[0], identifier],
                    statement.token,
                    dict(statement.metadata),
                )
                return [binding, assignment]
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
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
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
            self._synthetic_node_types[self._keep_synthetic_node(printed)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(printed)] = self._node_semantic_type(statement)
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
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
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
                self._synthetic_node_types[self._keep_synthetic_node(printed)] = self._node_semantic_type(statement)
                self._analysis["node_types"][self._keep_synthetic_node(printed)] = self._node_semantic_type(statement)
                staged = self._cps_normalize_statement(binding, position)
                return [*(staged or [binding]), printed]
        match_subject = self._cps_normalize_match_subject(statement, position)
        if match_subject is not None:
            return match_subject
        if (
            statement.type == ASTType.RETURN_STATEMENT
            and statement.children
            and statement.children[0].type == ASTType.PIPE_EXPRESSION
        ):
            expanded = self._cps_expand_pipe(statement.children[0])
            returned = ASTNode(ASTType.RETURN_STATEMENT, statement.value, [expanded], statement.token)
            return self._cps_normalize_statement(returned, position) or [returned]
        if (
            statement.type
            not in {
                ASTType.RETURN_STATEMENT,
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.DESTRUCTURING_DECLARATION,
                ASTType.DESTRUCTURING_ASSIGNMENT,
                ASTType.PERFORM_EXPRESSION,
            }
            or not statement.children
        ):
            return None
        expression = (
            statement
            if statement.type == ASTType.PERFORM_EXPRESSION
            else statement.children[1]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            else statement.children[0]
        )
        receiver = expression.metadata.get("junction_receiver_expression")
        if (
            expression.type == ASTType.CLASS_MEMBER_ACCESS
            and isinstance(receiver, ASTNode)
            and not self._handle_computation_is_pure(receiver)
        ):
            kind = self._node_semantic_type(receiver)
            name = f".sigil.effect.receiver.{position}"
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [receiver], receiver.token)
            self._synthetic_node_types[self._keep_synthetic_node(binding)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(binding)] = kind
            staged = self._cps_normalize_statement(binding, f"{position}.receiver")
            if staged is None and self._cps_effectful_call(receiver) is not None:
                staged = [binding]
            if staged is not None:
                metadata = dict(expression.metadata)
                metadata.pop("junction_receiver_expression", None)
                metadata.pop("resolved_receiver_symbol", None)
                metadata.pop("scalar_temporary_receiver", None)
                member = ASTNode(expression.type, name, expression.children, expression.token, metadata)
                self._synthetic_node_types[self._keep_synthetic_node(member)] = self._node_semantic_type(expression)
                self._analysis["node_types"][self._keep_synthetic_node(member)] = self._node_semantic_type(expression)
                children = (
                    [statement.children[0], member]
                    if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    else [member, *statement.children[1:]]
                )
                rewritten = ASTNode(
                    statement.type, statement.value, children, statement.token, dict(statement.metadata)
                )
                self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
                self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
                normalized = self._cps_normalize_statement(rewritten, f"{position}.member")
                return [*staged, *(normalized or [rewritten])]
        chained = self._cps_normalize_chain_value(statement, expression, position)
        if chained is not None:
            return chained
        if (
            statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
            and expression.type == ASTType.MATCH_EXPRESSION
            and self._cps_embedded_conditional(expression)
        ):
            name = f".sigil.effect.match.destructure.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
                self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
            staged = self._cps_normalize_statement(binding, f"{position}.match")
            if staged is not None:
                result = ASTNode(
                    statement.type,
                    statement.value,
                    [reference, statement.children[1]],
                    statement.token,
                    dict(statement.metadata),
                )
                return [*staged, result]
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and expression.type == ASTType.MATCH_EXPRESSION
            and isinstance(expression.value, ASTNode)
            and self._handle_computation_is_pure(expression.value)
            and self._cps_embedded_conditional(expression)
        ):
            return [statement]
        if (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and expression.type == ASTType.MATCH_EXPRESSION
            and isinstance(expression.value, ASTNode)
            and self._handle_computation_is_pure(expression.value)
            and self._cps_embedded_conditional(expression)
        ):
            name = f".sigil.effect.match.assignment.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
                self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
            assignment = ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], reference],
                statement.token,
                dict(statement.metadata),
            )
            return [binding, assignment]
        if (
            statement.type
            in {
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.RETURN_STATEMENT,
            }
            and expression.type == ASTType.LOGICAL_EXPRESSION
            and expression.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(expression.children) == 2
            and not self._handle_computation_is_pure(expression.children[0])
            and not self._handle_computation_is_pure(expression.children[1])
        ):
            left, right = expression.children
            name = f".sigil.effect.short.left.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
            for item in (reference, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = BOOL
                self._analysis["node_types"][self._keep_synthetic_node(item)] = BOOL
            staged = self._cps_normalize_statement(binding, f"{position}.left")
            if staged is None:
                return None
            logical = ASTNode(expression.type, expression.value, [reference, right], expression.token)
            self._synthetic_node_types[self._keep_synthetic_node(logical)] = BOOL
            self._analysis["node_types"][self._keep_synthetic_node(logical)] = BOOL
            children = (
                [statement.children[0], logical] if statement.type == ASTType.ASSIGNMENT_EXPRESSION else [logical]
            )
            rewritten = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
            self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
            normalized = self._cps_normalize_statement(rewritten, f"{position}.right")
            return [*staged, *normalized] if normalized is not None else None
        if (
            statement.type
            in {
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.RETURN_STATEMENT,
            }
            and expression.type == ASTType.LOGICAL_EXPRESSION
            and expression.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(expression.children) == 2
            and self._handle_computation_is_pure(expression.children[0])
            and not self._handle_computation_is_pure(expression.children[1])
            and (statement.type != ASTType.ASSIGNMENT_EXPRESSION or statement.children[0].type == ASTType.IDENTIFIER)
        ):
            left, right = expression.children
            if statement.type != ASTType.RETURN_STATEMENT:
                # The right operand must still read an outer binding of the declared name.
                name = f".sigil.effect.short.value.{position}"
                temp = f".sigil.effect.short.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.token)
                reference = ASTNode(ASTType.IDENTIFIER, temp, token=right.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], statement.token)
                staged = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(temp, None), [right], right.token)
                for node in (identifier, reference, binding, staged):
                    self._synthetic_node_types[self._keep_synthetic_node(node)] = BOOL
                    self._analysis["node_types"][self._keep_synthetic_node(node)] = BOOL
                evaluated = self._cps_normalize_statement(staged, f"{position}.short") or [staged]
                evaluated.append(ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[identifier, reference]))
                taken = ASTNode(
                    ASTType.IF_STATEMENT, identifier, evaluated if expression.value == TokenKeyword.AND else []
                )
                other = ASTNode(
                    ASTType.ELSE_STATEMENT, children=[] if expression.value == TokenKeyword.AND else evaluated
                )
                rewritten = ASTNode(
                    statement.type,
                    statement.value,
                    [statement.children[0], identifier]
                    if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    else [identifier],
                    statement.token,
                    dict(statement.metadata),
                )
                self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
                self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
                return [binding, ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, other]), rewritten]
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[right], token=statement.token)
            evaluated = self._cps_normalize_statement(returned, f"{position}.short") or [returned]
            literal = ASTNode(ASTType.BOOLEAN_LITERAL, expression.value == TokenKeyword.OR, token=expression.token)
            self._synthetic_node_types[self._keep_synthetic_node(literal)] = BOOL
            self._analysis["node_types"][self._keep_synthetic_node(literal)] = BOOL
            skipped = [ASTNode(ASTType.RETURN_STATEMENT, children=[literal], token=statement.token)]
            taken = ASTNode(
                ASTType.IF_STATEMENT,
                left,
                evaluated if expression.value == TokenKeyword.AND else skipped,
                expression.token,
            )
            other = ASTNode(
                ASTType.ELSE_STATEMENT, children=skipped if expression.value == TokenKeyword.AND else evaluated
            )
            return [ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, other], token=statement.token)]
        if (
            (
                statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
                or statement.type == ASTType.ASSIGNMENT_EXPRESSION
                and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            )
            and expression.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            and not self._handle_computation_is_pure(expression)
            and (expression.type == ASTType.COALESCE_EXPRESSION or self._cps_safe_perform(expression) is not None)
        ):
            name = f".sigil.effect.coalesce.assignment.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
                self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
            staged = self._cps_normalize_statement(binding, position) or [binding]
            assignment = ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], reference]
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                else [reference, statement.children[1]],
                statement.token,
                dict(statement.metadata),
            )
            return [*staged, assignment]
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION, ASTType.RETURN_STATEMENT}
            and expression.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            and not self._handle_computation_is_pure(expression.children[0])
            and not (
                expression.type == ASTType.COALESCE_EXPRESSION
                and self._cps_safe_perform(expression.children[0]) is not None
                and statement.type == ASTType.RETURN_STATEMENT
            )
        ):
            left, fallback = expression.children
            name = f".sigil.effect.coalesce.left.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
            for item in (reference, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(left)
                self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(left)
            staged = (
                [binding]
                if self._cps_normalized_prefix(left) or self._cps_safe_perform(left) is not None
                else self._cps_normalize_statement(binding, f"{position}.left")
            )
            if staged is None:
                return None
            coalesce = ASTNode(
                expression.type, expression.value, [reference, fallback], expression.token, dict(expression.metadata)
            )
            rewritten = ASTNode(statement.type, statement.value, [coalesce], statement.token, dict(statement.metadata))
            for item, kind in (
                (coalesce, self._node_semantic_type(expression)),
                (rewritten, self._node_semantic_type(statement)),
            ):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
            return [*staged, rewritten]
        staged_method = self._cps_normalize_method_defaults(statement, expression, position)
        if staged_method is not None:
            return staged_method
        mapped = self._cps_normalize_statement_value(statement, expression, position)
        if mapped is not None:
            return mapped
        if statement.type == ASTType.RETURN_STATEMENT and self._cps_effectful_call(expression) is not None:
            semantic_type = self._node_semantic_type(expression)
            name = f".sigil.effect.returned.{position}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(item)] = semantic_type
            return [binding, ASTNode(ASTType.RETURN_STATEMENT, children=[identifier], token=statement.token)]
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
                    self._synthetic_node_types[self._keep_synthetic_node(prefix)] = self._node_semantic_type(target)
                    self._analysis["node_types"][self._keep_synthetic_node(prefix)] = self._node_semantic_type(target)
                else:
                    prefix = spread.children[0]
            kind = self._node_semantic_type(prefix)
            name = f".sigil.effect.prefix.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=prefix.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [prefix], prefix.token)
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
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
                self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(identifier)] = kind
            identifiers.append(identifier)
        resumed_name = f".sigil.effect.resumed.{position}"
        resumed = ASTNode(ASTType.IDENTIFIER, resumed_name, token=performed.token)
        suspended = ASTNode(
            ASTType.VARIABLE_DECLARATION, ASTDeclaration(resumed_name, None), [performed], performed.token
        )
        for item in (resumed, suspended):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(performed)
            self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(performed)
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
            self._synthetic_node_types[self._keep_synthetic_node(spread)] = self._node_semantic_type(original_operand)
            self._analysis["node_types"][self._keep_synthetic_node(spread)] = self._node_semantic_type(original_operand)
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
        self._synthetic_node_types[self._keep_synthetic_node(returned_expression)] = self._node_semantic_type(target)
        self._analysis["node_types"][self._keep_synthetic_node(returned_expression)] = self._node_semantic_type(target)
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
            self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        if statement.type == ASTType.RETURN_STATEMENT and self._cps_effectful_call(returned_expression) is not None:
            return [*bindings, *self._cps_normalize_statement(rewritten, f"{position}.call")]
        return [*bindings, rewritten]

    def _cps_normalize_match_subject(self, statement, position):
        match = (
            statement
            if statement.type == ASTType.MATCH_STATEMENT
            else statement.children[1]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and len(statement.children) == 2
            and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and statement.children[1].type == ASTType.MATCH_EXPRESSION
            else statement.children[0]
            if statement.type in {ASTType.RETURN_STATEMENT, ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.children
            and statement.children[0].type == ASTType.MATCH_EXPRESSION
            else None
        )
        if match is not None and isinstance(match.value, ASTNode) and not self._handle_computation_is_pure(match.value):
            subject = match.value
            name = f".sigil.effect.match.subject.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=subject.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [subject], subject.token)
            for item in (reference, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(subject)
                self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(subject)
            staged = (
                [binding]
                if subject.type == ASTType.PERFORM_EXPRESSION
                else self._cps_normalize_statement(binding, f"{position}.subject")
            )
            if staged is not None:
                rewritten = ASTNode(match.type, reference, match.children, match.token, dict(match.metadata))
                self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(match)
                self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(match)
                if match is statement:
                    return [*staged, rewritten]
                children = (
                    [statement.children[0], rewritten]
                    if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    else [rewritten]
                )
                result = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
                self._synthetic_node_types[self._keep_synthetic_node(result)] = self._node_semantic_type(statement)
                self._analysis["node_types"][self._keep_synthetic_node(result)] = self._node_semantic_type(statement)
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    normalized = self._cps_normalize_statement(result, f"{position}.match")
                    if normalized is not None:
                        return [*staged, *normalized]
                return [*staged, result]
        return None
