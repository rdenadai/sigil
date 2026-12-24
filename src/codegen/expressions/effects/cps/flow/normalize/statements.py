"""Stage statement values in source order across effect suspensions."""

from src.analyzer.types import BOOL, IteratorType, JunctionType, MapType
from src.analyzer.walk import assigns
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class StatementCPSCodegenMixin:
    def _cps_normalize_try(self, statement, position):
        """Normalize a `try` with catches, and put its `finally` in a `try` around it."""
        protected, changed = self._cps_normalize_block(statement.value, position)
        clauses = []
        for index, clause in enumerate(statement.children):
            if clause.type == ASTType.CATCH_CLAUSE:
                body, normalized = self._cps_normalize_block(clause.children, f"{position}.catch.{index}")
                if normalized:
                    clause = ASTNode(clause.type, clause.value, body, clause.token, dict(clause.metadata))
                    changed = True
            clauses.append(clause)
        catches = [clause for clause in clauses if clause.type == ASTType.CATCH_CLAUSE]
        if catches and not self._cps_can_fail(protected):
            catches, changed = [], True
        finalizers = [clause for clause in clauses if clause.type != ASTType.CATCH_CLAUSE]
        if not changed and not (catches and finalizers):
            return None
        if not catches and not finalizers:
            return protected
        rewritten = ASTNode(statement.type, protected, catches or finalizers, statement.token, dict(statement.metadata))
        return [ASTNode(statement.type, [rewritten], finalizers) if catches and finalizers else rewritten]

    def _cps_can_fail(self, statements):
        """Report a `try`, or a loop over an iterator, whose error a `catch` around the statements takes."""
        pending = list(statements)
        while pending:
            node = pending.pop()
            if node.type == ASTType.TRY_EXPRESSION or (
                node.type == ASTType.FOR_STATEMENT
                and isinstance(self._node_semantic_type(node.children[len(node.value)]), IteratorType)
            ):
                return True
            if node.type not in {ASTType.LAMBDA_EXPRESSION, ASTType.FUNCTION_DECLARATION}:
                nested = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
                pending.extend(child for child in (*nested, *node.children) if isinstance(child, ASTNode))
        return False

    def _cps_normalize_for_iterable(self, statement, rewritten, position, start):
        iterable = statement.children[start - 1]
        semantic_type = self._node_semantic_type(iterable)
        if isinstance(semantic_type, JunctionType):
            return self._cps_normalize_junction_loop(statement, rewritten, position)
        # The loop keeps the value that it starts with, also when its body gives the variable another one.
        if iterable.type == ASTType.IDENTIFIER and not assigns(rewritten, str(iterable.value)):
            return None
        if iterable.type == ASTType.RANGE_EXPRESSION and self._handle_computation_is_pure(iterable):
            return None
        if iterable.type == ASTType.RANGE_EXPRESSION and any(
            not self._handle_computation_is_pure(bound) for bound in iterable.children
        ):
            stages = []
            bounds = []
            for index, bound in enumerate(iterable.children):
                kind = self._node_semantic_type(bound)
                name = f".sigil.effect.range.{position}.{index}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=bound.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [bound])
                for item in (identifier, binding):
                    self._cps_surface_type(item, kind)
                stages.extend(self._cps_stage_binding(binding, f"{position}.range.{index}"))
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
                if iterable.type == ASTType.IDENTIFIER or self._cps_normalized_prefix(iterable)
                else self._cps_stage_binding(binding, f"{position}.iterable")
            )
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

    def _cps_late_chained_perform(self, expression, position, name=None):
        """Lower a chained comparison to nested branches, which return the result or assign it to the local `name`."""
        if expression.type != ASTType.CHAINED_COMPARISON_EXPRESSION or not any(
            not self._handle_computation_is_pure(operand) for operand in expression.children
        ):
            return None
        initial = self._cps_chained_binding(expression.children[0], position, 0)
        if initial is None:
            return None

        def result(value):
            if name is None:
                return ASTNode(ASTType.RETURN_STATEMENT, children=[value])
            target = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            assignment = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[target, value])
            for item in (target, assignment):
                self._cps_surface_type(item, BOOL)
            return assignment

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
                return [*bindings, result(condition)]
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
                    ASTNode(ASTType.ELSE_STATEMENT, children=[result(missing)]),
                ],
            )
            return [*bindings, branch]

        later = compare(1, initial[1])
        return [*initial[0], *later] if later is not None else None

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
        if statement.type == ASTType.RETURN_STATEMENT:
            chained = self._cps_late_chained_perform(expression, position)
            if chained is not None:
                return chained
        elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            name = f".sigil.effect.chained.{position}"
            chained = self._cps_late_chained_perform(expression, position, name)
            if chained is not None:
                unset = ASTNode(ASTType.BOOLEAN_LITERAL, "false", token=expression.token)
                declared = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [unset], expression.token)
                chosen = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
                for item in (unset, declared, chosen):
                    self._cps_surface_type(item, BOOL)
                return [declared, *chained, self._cps_rebuild(statement, children=[chosen])]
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
        if (
            expression.type not in {ASTType.CAST_EXPRESSION, ASTType.UNARY_EXPRESSION, ASTType.TRY_EXPRESSION}
            or len(expression.children) != 1
        ):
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
        pure = self._handle_computation_is_pure(statement)
        if statement.type == ASTType.SAFE_MEMBER_EXPRESSION or statement.type == ASTType.TRY_EXPRESSION and not pure:
            name = f".sigil.effect.discard.{position}"
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [statement], statement.token)
            self._synthetic_node_types[self._keep_synthetic_node(binding)] = self._node_semantic_type(statement)
            self._analysis["node_types"][self._keep_synthetic_node(binding)] = self._node_semantic_type(statement)
            return self._cps_normalize_statement(binding, position) or [binding]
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
                    bindings.extend(self._cps_stage_binding(binding, f"{position}.{index}.{part_index}"))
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
