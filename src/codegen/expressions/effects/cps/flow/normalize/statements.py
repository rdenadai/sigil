"""Stage statement values in source order across effect suspensions."""

from src.analyzer.types import BOOL, INT32, MapType, ResultType
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from ..results import result_catch_parts


class StatementCPSCodegenMixin:
    def _cps_normalize_result_catch(self, statement, position):
        parts = result_catch_parts(statement)
        if parts is None and statement.type == ASTType.TRY_STATEMENT:
            for index, item in enumerate(statement.value):
                if item.type not in {ASTType.CALL_EXPRESSION, ASTType.ASSIGNMENT_EXPRESSION}:
                    continue
                selected = next(
                    (i for i, child in enumerate(item.children) if child.type == ASTType.TRY_EXPRESSION), None
                )
                if selected is None or selected != (1 if item.type == ASTType.ASSIGNMENT_EXPRESSION else 0):
                    continue
                expression = item.children[selected]
                kind = self._node_semantic_type(expression)
                name = f".sigil.effect.catch.operand.{position}.{index}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression])
                for node in (identifier, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(node)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(node)] = kind
                children = list(item.children)
                children[selected] = identifier
                metadata = dict(item.metadata)
                if "bound_arguments" in metadata:
                    metadata["bound_arguments"] = [
                        identifier if argument is expression else argument for argument in metadata["bound_arguments"]
                    ]
                rewritten = ASTNode(item.type, item.value, children, item.token, metadata)
                rewritten_type = self._node_semantic_type(item)
                if rewritten_type is not None:
                    self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = rewritten_type
                    self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = rewritten_type
                protected = ASTNode(
                    statement.type,
                    [*statement.value[:index], binding, rewritten, *statement.value[index + 1 :]],
                    statement.children,
                    statement.token,
                    dict(statement.metadata),
                )
                return self._cps_normalize_result_catch(protected, position)
        if parts is None:
            return None
        try_index, binding, following, catches, finally_clauses = parts
        if (
            len(finally_clauses) > 1
            or not catches
            or catches[-1].type != ASTType.CATCH_CLAUSE
            or any(caught.type != ASTType.CATCH_CLAUSE or not caught.children for caught in catches)
        ):
            return None
        source = binding.children[0].children[0]
        source_type = self._node_semantic_type(source)
        if not isinstance(source_type, ResultType) or (
            source.type != ASTType.PERFORM_EXPRESSION
            and self._cps_effectful_call(source) is None
            and not self._handle_computation_is_pure(source)
        ):
            return None
        if any(
            item.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and item.children
            and item.children[0].type == ASTType.TRY_EXPRESSION
            for item in following
        ):
            nested = ASTNode(ASTType.TRY_STATEMENT, list(following), list(catches))
            following = self._cps_normalize_result_catch(nested, f"{position}.next")
            if following is None:
                return None
        following = self._cps_normalize_block(following, f"{position}.success")[0]
        if catches[-1].value is not None and catches[-1].value.type != ASTType.WILDCARD_PATTERN:
            if following:
                returned = following[-1]
                if returned.type != ASTType.RETURN_STATEMENT or not returned.children:
                    return None
                kind = self._node_semantic_type(returned.children[0])
            else:
                kind = getattr(self, "_cps_normalizing_return_type", None)
            if not isinstance(kind, ResultType) or kind.error != source_type.error:
                return None
            error_name = f".sigil.effect.catch.error.{position}"
            error = ASTNode(ASTType.IDENTIFIER, error_name)
            propagated = ASTNode(
                ASTType.CALL_EXPRESSION,
                "Err",
                [error],
                metadata={"resolved_symbol": self._analysis["symbols"]["Err"]},
            )
            for node, node_type in ((error, source_type.error), (propagated, kind)):
                self._synthetic_node_types[self._keep_synthetic_node(node)] = node_type
                self._analysis["node_types"][self._keep_synthetic_node(node)] = node_type
            catches.append(
                ASTNode(
                    ASTType.CATCH_CLAUSE,
                    ASTNode(ASTType.IDENTIFIER_PATTERN, error_name),
                    [ASTNode(ASTType.RETURN_STATEMENT, children=[propagated])],
                )
            )
        name = f".sigil.effect.catch.{position}"
        staged = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [source], source.token)
        subject = ASTNode(ASTType.IDENTIFIER, name, token=source.token)
        for node in (staged, subject):
            self._synthetic_node_types[self._keep_synthetic_node(node)] = source_type
            self._analysis["node_types"][self._keep_synthetic_node(node)] = source_type
        ok = ASTNode(ASTType.RESULT_PATTERN, "Ok", [ASTNode(ASTType.IDENTIFIER_PATTERN, binding.value.name)])
        arms = [
            (ok, following),
            *(
                (
                    caught.value
                    if caught.value is not None
                    and caught.value.type == ASTType.RESULT_PATTERN
                    and caught.value.value == "Ok"
                    else ASTNode(
                        ASTType.RESULT_PATTERN,
                        "Err",
                        [
                            self._catch_payload_pattern(caught.value)
                            if caught.value is not None
                            else ASTNode(ASTType.WILDCARD_PATTERN)
                        ],
                    ),
                    self._cps_normalize_block(caught.children, f"{position}.catch.{index}")[0],
                )
                for index, caught in enumerate(catches)
            ),
        ]
        matched = ASTNode(
            ASTType.MATCH_STATEMENT,
            subject,
            [
                ASTNode(ASTType.MATCH_ARM, children=[pattern, *body], metadata={"cps_arm": True})
                for pattern, body in arms
            ],
            statement.token,
        )
        body = [*statement.value[:try_index], staged, matched]
        return [ASTNode(ASTType.TRY_STATEMENT, body, finally_clauses)] if finally_clauses else body

    def _cps_contains_eager_try(self, expression):
        return (
            expression.type == ASTType.TRY_EXPRESSION
            or expression.type
            in {
                ASTType.CALL_EXPRESSION,
                ASTType.BINARY_EXPRESSION,
                ASTType.CAST_EXPRESSION,
                ASTType.UNARY_EXPRESSION,
                ASTType.LIST_LITERAL,
                ASTType.TUPLE_LITERAL,
                ASTType.ARRAY_LITERAL,
                ASTType.SET_LITERAL,
                ASTType.PERFORM_EXPRESSION,
            }
            and any(self._cps_contains_eager_try(child) for child in expression.children)
        )

    def _cps_normalize_nested_try(self, statement, expression, position):
        if statement.type not in {
            ASTType.RETURN_STATEMENT,
            ASTType.VARIABLE_DECLARATION,
            ASTType.CONSTANT_DECLARATION,
        } or (
            expression.type
            not in {
                ASTType.CALL_EXPRESSION,
                ASTType.BINARY_EXPRESSION,
                ASTType.CAST_EXPRESSION,
                ASTType.UNARY_EXPRESSION,
                ASTType.LIST_LITERAL,
                ASTType.TUPLE_LITERAL,
                ASTType.ARRAY_LITERAL,
                ASTType.SET_LITERAL,
                ASTType.PERFORM_EXPRESSION,
            }
        ):
            return None
        selected = next(
            (index for index, child in enumerate(expression.children) if self._cps_contains_eager_try(child)), None
        )
        if selected is None:
            return None
        stages = []
        arguments = list(expression.children)
        for index, child in enumerate(arguments[: selected + 1]):
            kind = self._node_semantic_type(child)
            if not self._cps_supported_operation_result(kind):
                return None
            name = f".sigil.effect.try.argument.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=child.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [child])
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
            if index == selected:
                normalized = (
                    self._cps_normalize_try_binding(binding, child, f"{position}.{index}")
                    if child.type == ASTType.TRY_EXPRESSION
                    else self._cps_normalize_nested_try(binding, child, f"{position}.{index}")
                )
                if normalized is None:
                    return None
                stages.extend(normalized)
            elif self._handle_computation_is_pure(child):
                stages.append(binding)
            else:
                return None
            arguments[index] = identifier
        metadata = dict(expression.metadata)
        if metadata.get("bound_arguments") is not None:
            replacements = {id(old): new for old, new in zip(expression.children, arguments, strict=True)}
            metadata["bound_arguments"] = [
                replacements.get(id(argument), argument) for argument in metadata["bound_arguments"]
            ]
        returned = ASTNode(expression.type, expression.value, arguments, expression.token, metadata)
        self._synthetic_node_types[self._keep_synthetic_node(returned)] = self._node_semantic_type(expression)
        self._analysis["node_types"][self._keep_synthetic_node(returned)] = self._node_semantic_type(expression)
        rewritten = ASTNode(statement.type, statement.value, [returned], statement.token, dict(statement.metadata))
        if statement.type != ASTType.RETURN_STATEMENT:
            self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        return [*stages, rewritten]

    def _cps_normalize_try_binding(self, statement, expression, position):
        if statement.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} or (
            expression.type != ASTType.TRY_EXPRESSION or len(expression.children) != 1
        ):
            return None
        source = expression.children[0]
        source_type = self._node_semantic_type(source)
        if not isinstance(source_type, ResultType) or not self._cps_stageable_default(source):
            return None
        name = f".sigil.effect.try.{position}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=source.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [source], source.token)
        for item in (identifier, binding):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = source_type
            self._analysis["node_types"][self._keep_synthetic_node(item)] = source_type
        staged = [binding] if self._cps_normalized_prefix(source) else self._cps_normalize_statement(binding, position)
        if staged is None:
            return None
        resumed = ASTNode(
            ASTType.TRY_EXPRESSION, children=[identifier], token=expression.token, metadata={"cps_try": True}
        )
        self._synthetic_node_types[self._keep_synthetic_node(resumed)] = self._node_semantic_type(expression)
        self._analysis["node_types"][self._keep_synthetic_node(resumed)] = self._node_semantic_type(expression)
        rewritten = ASTNode(statement.type, statement.value, [resumed], statement.token, dict(statement.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        return [*staged, rewritten]

    def _cps_normalize_for_iterable(self, statement, rewritten, position, start):
        iterable = statement.children[start - 1]
        semantic_type = self._node_semantic_type(iterable)
        if iterable.type == ASTType.IDENTIFIER:
            return None
        if iterable.type == ASTType.RANGE_EXPRESSION and self._handle_computation_is_pure(iterable):
            return None
        if iterable.type == ASTType.RANGE_EXPRESSION and any(
            not self._handle_computation_is_pure(bound) for bound in iterable.children
        ):
            stages = []
            bounds = []
            for index, bound in enumerate(iterable.children):
                if self._node_semantic_type(bound) != INT32:
                    return None
                name = f".sigil.effect.range.{position}.{index}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=bound.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [bound])
                for item in (identifier, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = INT32
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = INT32
                if self._cps_normalized_prefix(bound):
                    stages.append(binding)
                else:
                    normalized = self._cps_normalize_statement(binding, f"{position}.range.{index}")
                    if normalized is None:
                        return None
                    stages.extend(normalized)
                bounds.append(identifier)
            value = ASTNode(iterable.type, iterable.value, bounds, iterable.token, dict(iterable.metadata))
            self._synthetic_node_types[self._keep_synthetic_node(value)] = semantic_type
            self._analysis["node_types"][self._keep_synthetic_node(value)] = semantic_type
        elif self._cps_managed_result_type(semantic_type):
            name = f".sigil.effect.iterable.{position}"
            value = ASTNode(ASTType.IDENTIFIER, name, token=iterable.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [iterable])
            for item in (value, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(item)] = semantic_type
            stages = (
                [binding]
                if self._cps_normalized_prefix(iterable)
                else self._cps_normalize_statement(binding, f"{position}.iterable")
            )
            if stages is None:
                return None
        else:
            return None
        loop = ASTNode(
            statement.type,
            statement.value,
            [*statement.children[: start - 1], value, *rewritten],
            statement.token,
            dict(statement.metadata),
        )
        return [*stages, loop]

    def _cps_chained_binding(self, operand, position, index):
        kind = self._node_semantic_type(operand)
        if not self._cps_supported_operation_result(kind):
            return None
        name = f".sigil.effect.chain.{position}.{index}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=operand.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [operand])
        for item in (identifier, binding):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
        if self._cps_normalized_prefix(operand):
            return [binding], identifier
        stages = self._cps_normalize_statement(binding, f"{position}.chain.{index}")
        return (stages, identifier) if stages is not None else None

    def _cps_late_chained_perform(self, expression, position):
        if expression.type != ASTType.CHAINED_COMPARISON_EXPRESSION or not any(
            not self._handle_computation_is_pure(operand) for operand in expression.children
        ):
            return None
        initial = self._cps_chained_binding(expression.children[0], position, 0)
        if initial is None:
            return None
        operators = expression.value
        tokens = expression.metadata["operator_tokens"]

        def compare(index, previous):
            staged = self._cps_chained_binding(expression.children[index], position, index)
            if staged is None:
                return None
            bindings, current = staged
            condition = ASTNode(
                ASTType.LOGICAL_EXPRESSION, operators[index - 1].value, [previous, current], tokens[index - 1]
            )
            self._synthetic_node_types[self._keep_synthetic_node(condition)] = BOOL
            self._analysis["node_types"][self._keep_synthetic_node(condition)] = BOOL
            if index == len(expression.children) - 1:
                return [*bindings, ASTNode(ASTType.RETURN_STATEMENT, children=[condition])]
            later = compare(index + 1, current)
            if later is None:
                return None
            missing = ASTNode(ASTType.BOOLEAN_LITERAL, False)
            self._synthetic_node_types[self._keep_synthetic_node(missing)] = BOOL
            self._analysis["node_types"][self._keep_synthetic_node(missing)] = BOOL
            branch = ASTNode(
                ASTType.CONDITIONAL_STATEMENT,
                children=[
                    ASTNode(ASTType.IF_STATEMENT, condition, later),
                    ASTNode(ASTType.ELSE_STATEMENT, children=[ASTNode(ASTType.RETURN_STATEMENT, children=[missing])]),
                ],
            )
            return [*bindings, branch]

        later = compare(1, initial[1])
        return [*initial[0], *later] if later is not None else None

    @staticmethod
    def _cps_composable_type(node_type):
        return node_type in {
            ASTType.BINARY_EXPRESSION,
            ASTType.LOGICAL_EXPRESSION,
            ASTType.CHAINED_COMPARISON_EXPRESSION,
            ASTType.LIST_LITERAL,
            ASTType.TUPLE_LITERAL,
            ASTType.ARRAY_LITERAL,
            ASTType.SET_LITERAL,
            ASTType.MAP_LITERAL,
            ASTType.CALL_EXPRESSION,
            ASTType.CAST_EXPRESSION,
            ASTType.UNARY_EXPRESSION,
            ASTType.TERNARY_EXPRESSION,
            ASTType.MATCH_EXPRESSION,
        }

    def _cps_chained_operands(self, expression):
        if expression.type != ASTType.CHAINED_COMPARISON_EXPRESSION or len(expression.children) < 3:
            return None
        first, performed, *suffix = expression.children
        if (
            not self._handle_computation_is_pure(first)
            or self._handle_computation_is_pure(performed)
            or not self._cps_stageable_default(performed)
            or any(not self._handle_computation_is_pure(child) for child in suffix)
        ):
            return None
        return [first], performed, suffix

    def _cps_stageable_default(self, expression):
        return (
            self._cps_normalized_prefix(expression)
            or self._cps_normalized_operands(expression) is not None
            or self._cps_embedded_conditional(expression)
        )

    def _cps_expand_pipe(self, expression):
        if expression.type != ASTType.PIPE_EXPRESSION:
            return expression
        left, right = expression.children
        if "pipe_member_call" in expression.metadata:
            lowered = self._cps_expand_piped_argument(expression.metadata["pipe_member_call"])
        elif right.type == ASTType.IDENTIFIER:
            lowered = ASTNode(ASTType.CALL_EXPRESSION, right.value, [left], right.token, dict(expression.metadata))
        elif right.type == ASTType.CALL_EXPRESSION:
            lowered = ASTNode(
                ASTType.CALL_EXPRESSION, right.value, [left, *right.children], right.token, dict(expression.metadata)
            )
        else:
            lowered = self._replace_pipe_placeholder(right, left)
        result_type = self._node_semantic_type(expression)
        self._synthetic_node_types[self._keep_synthetic_node(lowered)] = result_type
        self._analysis["node_types"][self._keep_synthetic_node(lowered)] = result_type
        return lowered

    def _cps_expand_piped_argument(self, node):
        """Expand the piped value of a stage's call: the first argument of `f(piped, a)` or `m.f(piped, a)`."""
        first = node.children[0] if node.children else None
        if first is None or self._handle_computation_is_pure(first):
            return node
        if first.type == ASTType.PIPE_EXPRESSION:
            expanded = self._cps_expand_pipe(first)
        elif first.type == ASTType.CAST_EXPRESSION or node.type == ASTType.CLASS_MEMBER_ACCESS:
            expanded = self._cps_expand_piped_argument(first)
        else:
            return node
        if expanded is first:
            return node
        metadata = dict(node.metadata)
        if "bound_arguments" in metadata:
            metadata["bound_arguments"] = [
                expanded if argument is first else argument for argument in metadata["bound_arguments"]
            ]
        copy = ASTNode(node.type, node.value, [expanded, *node.children[1:]], node.token, metadata)
        semantic_type = self._node_semantic_type(node)
        if semantic_type is not None:
            self._synthetic_node_types[self._keep_synthetic_node(copy)] = semantic_type
            self._analysis["node_types"][self._keep_synthetic_node(copy)] = semantic_type
        return copy

    def _cps_coerce_argument_binding(self, identifier, expected):
        if self._node_semantic_type(identifier) == expected:
            return None, identifier
        converted_name = f"{identifier.value}.converted"
        cast = ASTNode(
            ASTType.CAST_EXPRESSION,
            children=[identifier],
            token=identifier.token,
            metadata={"implicit_conversion": True},
        )
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(converted_name, None), [cast])
        reference = ASTNode(ASTType.IDENTIFIER, converted_name, token=identifier.token)
        for item in (cast, binding, reference):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = expected
            self._analysis["node_types"][self._keep_synthetic_node(item)] = expected
        return binding, reference

    def _cps_method_spread_bindings(self, source, indices, kinds, name):
        patterns = []
        identifiers = []
        conversions = []
        tuple_type = self._node_semantic_type(source)
        for offset, index in enumerate(indices):
            element_name = f"{name}.{offset}"
            pattern = ASTNode(ASTType.IDENTIFIER_PATTERN, element_name, token=source.token)
            identifier = ASTNode(ASTType.IDENTIFIER, element_name, token=source.token)
            kind = tuple_type.elements[offset]
            for item in (pattern, identifier):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
            patterns.append(pattern)
            binding, identifier = self._cps_coerce_argument_binding(identifier, kinds[index])
            if binding is not None:
                conversions.append(binding)
            identifiers.append(identifier)
        pattern = ASTNode(ASTType.TUPLE_PATTERN, children=patterns, token=source.token)
        return [ASTNode(ASTType.DESTRUCTURING_DECLARATION, children=[source, pattern]), *conversions], identifiers

    def _cps_normalize_statement_value(self, statement, expression, position):
        nested = self._cps_normalize_nested_try(statement, expression, position)
        if nested is not None:
            return nested
        staged = self._cps_normalize_try_binding(statement, expression, position)
        if staged is not None:
            return staged
        if statement.type == ASTType.RETURN_STATEMENT:
            chained = self._cps_late_chained_perform(expression, position)
            if chained is not None:
                return chained
        if (
            statement.type == ASTType.RETURN_STATEMENT
            and expression.type == ASTType.TERNARY_EXPRESSION
            and any(not self._handle_computation_is_pure(child) for child in expression.children)
        ):
            condition, taken, skipped = expression.children
            branch = ASTNode(
                ASTType.CONDITIONAL_STATEMENT,
                children=[
                    ASTNode(ASTType.IF_STATEMENT, condition, [ASTNode(ASTType.RETURN_STATEMENT, children=[taken])]),
                    ASTNode(ASTType.ELSE_STATEMENT, children=[ASTNode(ASTType.RETURN_STATEMENT, children=[skipped])]),
                ],
            )
            rewritten, _ = self._cps_normalize_block([branch], position)
            return rewritten
        return self._cps_normalize_map_literal(statement, expression, position)

    def _cps_unary_operands(self, expression):
        if expression.type not in {ASTType.CAST_EXPRESSION, ASTType.UNARY_EXPRESSION} or len(expression.children) != 1:
            return None
        child = expression.children[0]
        if self._handle_computation_is_pure(child) or (
            not self._cps_normalized_prefix(child)
            and self._cps_normalized_operands(child) is None
            and not self._cps_embedded_conditional(child)
        ):
            return None
        return [], child, []

    def _cps_normalize_control_statement(self, statement, position):
        if statement.type == ASTType.TRY_EXPRESSION:
            name = f".sigil.effect.try.discard.{position}"
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [statement], statement.token)
            self._synthetic_node_types[self._keep_synthetic_node(binding)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(binding)] = self._node_semantic_type(statement)
            return self._cps_normalize_try_binding(binding, statement, position)
        if statement.type != ASTType.ASSERT_STATEMENT or not statement.children:
            return None
        condition = statement.children[0]
        if self._handle_computation_is_pure(condition):
            return None
        name = f".sigil.effect.assert.{position}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [condition])
        for item in (identifier, binding):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = BOOL
            self._analysis["node_types"][self._keep_synthetic_node(item)] = BOOL
        staged = (
            [binding] if self._cps_normalized_prefix(condition) else self._cps_normalize_statement(binding, position)
        )
        if staged is None:
            return None
        return [*staged, ASTNode(ASTType.ASSERT_STATEMENT, statement.value, [identifier], statement.token)]

    def _cps_normalize_map_literal(self, statement, expression, position):
        if expression.type != ASTType.MAP_LITERAL or statement.type not in {
            ASTType.RETURN_STATEMENT,
            ASTType.VARIABLE_DECLARATION,
            ASTType.CONSTANT_DECLARATION,
        }:
            return None
        map_type = self._node_semantic_type(expression)
        if not isinstance(map_type, MapType):
            return None
        bindings = []
        entries = []
        suspended = False
        for index, entry in enumerate(expression.children):
            parts = []
            for part_index, (child, kind) in enumerate(
                zip(entry.children, (map_type.key, map_type.value), strict=True)
            ):
                if not self._cps_supported_operation_result(kind):
                    return None
                name = f".sigil.effect.map.{position}.{index}.{part_index}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=child.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [child], child.token)
                for item in (identifier, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                if self._cps_normalized_prefix(child):
                    bindings.append(binding)
                    suspended |= not self._handle_computation_is_pure(child)
                else:
                    staged = self._cps_normalize_statement(binding, f"{position}.{index}.{part_index}")
                    if staged is None:
                        return None
                    bindings.extend(staged)
                    suspended = True
                parts.append(identifier)
            entries.append(ASTNode(ASTType.MAP_ENTRY, children=parts, token=entry.token))
        if not suspended:
            return None
        literal = ASTNode(ASTType.MAP_LITERAL, expression.value, entries, expression.token, dict(expression.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(literal)] = map_type
        self._analysis["node_types"][self._keep_synthetic_node(literal)] = map_type
        rewritten = ASTNode(statement.type, statement.value, [literal], statement.token, dict(statement.metadata))
        if statement.type != ASTType.RETURN_STATEMENT:
            self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        return [*bindings, rewritten]
