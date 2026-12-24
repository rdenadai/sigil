"""Turn handler clause matches whose arms perform into branches before the clause is normalized."""

from itertools import count

from src.analyzer.types import BOOL, NONE, OptionType, UnionType
from src.lexer import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

_NAMES = count()
# Operands whose value a suspension to the outer handler cannot change; a clause local changes only by its own
# assignments.
_STABLE = {
    ASTType.IDENTIFIER,
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.NONE_LITERAL,
}
# Nodes that evaluate every child, left to right, before their own work.
_EAGER = {
    ASTType.NAMED_ARGUMENT,
    ASTType.SPREAD_EXPRESSION,
    ASTType.VARIABLE_DECLARATION,
    ASTType.CONSTANT_DECLARATION,
    ASTType.ASSIGNMENT_EXPRESSION,
    ASTType.RETURN_STATEMENT,
    ASTType.RESUME_EXPRESSION,
    ASTType.ABORT_EXPRESSION,
    ASTType.BINARY_EXPRESSION,
    ASTType.UNARY_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.STRING_TEMPLATE,
    ASTType.TUPLE_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.MATRIX_LITERAL,
}
_TEMPLATE_STATEMENTS = {
    ASTType.VARIABLE_DECLARATION,
    ASTType.CONSTANT_DECLARATION,
    ASTType.ASSIGNMENT_EXPRESSION,
    ASTType.RETURN_STATEMENT,
    ASTType.CALL_EXPRESSION,
}


class ClauseMatchValueCPSCodegenMixin:
    def _cps_clause_value_matches(self, statements):
        """Rewrite the matches of a clause block whose arms perform into statements the clause lowering stages.

        The clause lowering stages a perform in a branch, but not one in a match arm. A match value becomes a
        match statement whose arms assign an option local, read back after it, and a literal match statement
        becomes branches, which are normalized like any other branch.
        """
        lowered = []
        pending = list(statements)
        while pending:
            statement = self._cps_clause_bind_templates(pending.pop(0), lowered)
            spilled = self._cps_clause_spill_match(statement)
            if spilled is not None:
                head, statement = spilled
                lowered.extend(head)
                if statement is not None:
                    # The statement may evaluate another match.
                    pending.insert(0, statement)
                continue
            if statement.type == ASTType.MATCH_STATEMENT and any(
                not self._handle_computation_is_pure(arm.children[-1]) for arm in statement.children
            ):
                branches = self._cps_clause_lower_matches([statement])
                if branches[0] is not statement:
                    lowered.extend(self._cps_clause_value_matches(branches))
                    continue
            lowered.append(self._cps_clause_value_blocks(statement))
        return lowered

    def _cps_clause_bind_templates(self, statement, prefix):
        """Bind the effectful parts of the templates of `statement`, as the surface pass does for a clause.

        An arm reaches the block only now. The statement is copied first: a block an arm runs is shared by
        every arm.
        """
        if statement.type not in _TEMPLATE_STATEMENTS or all(
            child.type != ASTType.STRING_TEMPLATE or self._handle_computation_is_pure(child)
            for child in statement.children
        ):
            return statement
        statement = self._cps_clause_rebuilt(statement, list(statement.children))
        saved = self._cps_surface_clause_depth
        self._cps_surface_clause_depth = saved + 1
        try:
            self._cps_surface_templates(statement, prefix)
        finally:
            self._cps_surface_clause_depth = saved
        return statement

    def _cps_clause_value_blocks(self, statement):
        if statement.type == ASTType.CONDITIONAL_STATEMENT:
            arms = [
                ASTNode(arm.type, arm.value, self._cps_clause_value_matches(arm.children), arm.token, arm.metadata)
                for arm in statement.children
            ]
            if all(
                _same(arm.children, original.children) for arm, original in zip(arms, statement.children, strict=True)
            ):
                return statement
            return ASTNode(statement.type, statement.value, arms, statement.token, statement.metadata)
        if statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
            start = len(statement.value) + 1 if statement.type == ASTType.FOR_STATEMENT else 0
            body = self._cps_clause_value_matches(statement.children[start:])
            if _same(body, statement.children[start:]):
                return statement
            children = [*statement.children[:start], *body]
            return ASTNode(statement.type, statement.value, children, statement.token, statement.metadata)
        return statement

    def _cps_clause_spill_match(self, statement):
        """Split off an effectful match that `statement` evaluates, or the short-circuit operator around it.

        Returns the statements that run first and what remains of `statement`, or None. The operands evaluated
        before the match are bound to locals first, in order, so no effect moves.
        """
        path = self._cps_clause_match_path(statement)
        if not path:
            return None
        prefix = []
        statement = self._cps_clause_bind_operands(statement, path, prefix)
        for depth in range(len(path)):
            node = self._cps_clause_node_at(statement, path[:depth])
            if _short_circuit(node) and path[depth] == 1:
                value = self._cps_clause_short_circuit(node, prefix)
                return prefix, self._cps_clause_replace(statement, path[:depth], value)
        matched = self._cps_clause_node_at(statement, path)
        if statement.type == ASTType.RETURN_STATEMENT and path == [0]:
            # `return match` ends the block, so each arm returns its own value; an arm that aborts already ends.
            statements = [
                arm.children[-1]
                if arm.children[-1].type == ASTType.ABORT_EXPRESSION
                else self._cps_clause_replace(statement, path, arm.children[-1])
                for arm in matched.children
            ]
            return [*prefix, *self._cps_clause_branch_match(matched, statements)], None
        kind = self._node_semantic_type(matched)
        if isinstance(kind, UnionType) and NONE in kind.members:
            # Arms of a value and `None` join to a union; the option holds the same values.
            others = tuple(member for member in kind.members if member != NONE)
            kind = OptionType(others[0] if len(others) == 1 else UnionType(others))
        option = kind if isinstance(kind, OptionType) else OptionType(kind)
        local = self._cps_clause_local(ASTNode(ASTType.NONE_LITERAL, token=matched.token), option, prefix)
        assignments = []
        for arm in matched.children:
            target = ASTNode(ASTType.IDENTIFIER, local.value, token=arm.token)
            assignment = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, None, [target, arm.children[-1]])
            for item in (target, assignment):
                self._cps_clause_value_type(item, option)
            assignments.append(assignment)
        prefix.extend(self._cps_clause_branch_match(matched, assignments))
        if option is not kind:
            # Every arm assigned the option, so its payload is the value.
            payload = ASTNode(ASTType.IDENTIFIER, local.value, token=matched.token, metadata={"cps_option_part": 1})
            self._cps_clause_value_type(payload, kind)
            local = self._cps_clause_local(payload, kind, prefix)
        return prefix, self._cps_clause_replace(statement, path, local)

    def _cps_clause_branch_match(self, matched, statements):
        """Return a match statement on the subject of `matched` whose arms run `statements`, lowered."""
        arms = [
            ASTNode(
                arm.type,
                arm.value,
                [
                    *arm.children[:-1],
                    self._cps_clause_arm_block(
                        self._cps_clause_value_matches(self._cps_hoist_resume_block([item], ())), arm.token
                    ),
                ],
                arm.token,
                arm.metadata,
            )
            for arm, item in zip(matched.children, statements, strict=True)
        ]
        branched = ASTNode(ASTType.MATCH_STATEMENT, matched.value, arms, matched.token, matched.metadata)
        lowered = self._cps_clause_lower_matches([branched])
        if lowered[0] is branched:
            # Other patterns keep their match; its stage runs an arm block as its steps, so normalize them now.
            for arm in arms:
                block = arm.children[-1].children[0]
                block.children[:] = self._cps_clause_normalize_steps(block.children, f"match.{next(_NAMES)}")
        return lowered

    def _cps_clause_short_circuit(self, node, prefix):
        """Lower `left and right`, `left or right` or `left ?? right` to a local that only `if` runs `right` for.

        Returns the expression that reads the result.
        """
        left, right = node.children
        kind = self._node_semantic_type(node)
        if node.type == ASTType.COALESCE_EXPRESSION:
            left_kind = self._node_semantic_type(left)
            local = self._cps_clause_local(left, left_kind, prefix)
            present = ASTNode(ASTType.IDENTIFIER, local.value, token=node.token, metadata={"cps_option_part": 0})
            condition = self._cps_clause_not(present)
            result = local
            if left_kind != kind:
                result = ASTNode(ASTType.IDENTIFIER, local.value, token=node.token, metadata={"cps_option_part": 1})
                self._cps_clause_value_type(result, kind)
        else:
            local = self._cps_clause_local(left, BOOL, prefix)
            condition = local if node.value == TokenKeyword.AND else self._cps_clause_not(local)
            result = local
        target = ASTNode(ASTType.IDENTIFIER, local.value, token=node.token)
        assignment = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, None, [target, right])
        for item in (target, assignment):
            self._cps_clause_value_type(item, self._node_semantic_type(local))
        taken = ASTNode(ASTType.IF_STATEMENT, condition, [assignment], node.token)
        prefix.extend(self._cps_clause_value_matches([ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken])]))
        return result

    def _cps_clause_short_circuit_supported(self, node):
        if not _short_circuit(node):
            return False
        if node.type != ASTType.COALESCE_EXPRESSION:
            return True
        # The left option holds the result, or its payload does.
        kind, left = self._node_semantic_type(node), self._node_semantic_type(node.children[0])
        return left == kind or left == OptionType(kind)

    def _cps_clause_not(self, operand):
        negated = ASTNode(ASTType.UNARY_EXPRESSION, TokenKeyword.NOT, [operand], operand.token)
        self._cps_clause_value_type(negated, BOOL)
        return negated

    def _cps_clause_local(self, value, kind, prefix):
        """Bind `value` to a new local of `kind` at the end of `prefix`, and return an identifier for it."""
        name = f".sigil.effect.clause.value.{next(_NAMES)}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [value], value.token)
        local = ASTNode(ASTType.IDENTIFIER, name, token=value.token)
        for item in (binding, local):
            self._cps_clause_value_type(item, kind)
        prefix.append(binding)
        return local

    def _cps_clause_arm_block(self, steps, token):
        """Wrap the steps of an arm as `if true:` so the arm holds one node, marked for the stages to unwrap."""
        condition = ASTNode(ASTType.BOOLEAN_LITERAL, "true", token=token)
        self._cps_clause_value_type(condition, BOOL)
        taken = ASTNode(ASTType.IF_STATEMENT, condition, steps, token)
        return ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken], token=token, metadata={"cps_clause_arm": True})

    def _cps_clause_normalize_steps(self, steps, path):
        return [
            lowered
            for index, node in enumerate(self._cps_normalize_block(steps, path)[0])
            for lowered in self._cps_clause_normalize_nested_assignments(node, f"{path}.{index}")
        ]

    def _cps_clause_match_path(self, node):
        """Return the child indexes from `node` to an effectful match it evaluates, or None.

        The right side of a short-circuit operator runs only when the left side does not decide the result.
        Omitted arguments take their defaults at the call, after the arguments, so the rewrite keeps their order.
        """
        if node.type == ASTType.MATCH_EXPRESSION:
            return [] if not self._handle_computation_is_pure(node) else None
        if (
            node.type not in _EAGER
            and not (node.type == ASTType.LOGICAL_EXPRESSION and node.value not in {TokenKeyword.AND, TokenKeyword.OR})
            and not self._cps_clause_short_circuit_supported(node)
            # The target of an assignment is not an operand to bind.
            or node.type == ASTType.ASSIGNMENT_EXPRESSION
            and node.children[0].type != ASTType.IDENTIFIER
        ):
            return None
        for index, child in enumerate(node.children):
            path = self._cps_clause_match_path(child)
            if path is not None:
                return [index, *path]
        return None

    def _cps_clause_bind_operands(self, node, path, prefix):
        """Bind each operand that `node` evaluates before the match at `path` to a local, in order."""
        if not path:
            return node
        index = path[0]
        children = list(node.children)
        start = 1 if node.type == ASTType.ASSIGNMENT_EXPRESSION else 0
        for position in range(start, index):
            operand = children[position]
            if operand.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
                if operand.children[0].type not in _STABLE:
                    value = self._cps_clause_local(
                        operand.children[0], self._node_semantic_type(operand.children[0]), prefix
                    )
                    children[position] = self._cps_clause_rebuilt(operand, [value])
            elif operand.type not in _STABLE:
                children[position] = self._cps_clause_local(operand, self._node_semantic_type(operand), prefix)
        if not _short_circuit(node) or index == 0:
            children[index] = self._cps_clause_bind_operands(children[index], path[1:], prefix)
        return self._cps_clause_rebuilt(node, children)

    def _cps_clause_node_at(self, node, path):
        for index in path:
            node = node.children[index]
        return node

    def _cps_clause_replace(self, node, path, replacement):
        if not path:
            return replacement
        children = list(node.children)
        children[path[0]] = self._cps_clause_replace(children[path[0]], path[1:], replacement)
        return self._cps_clause_rebuilt(node, children)

    def _cps_clause_rebuilt(self, node, children):
        rebuilt = ASTNode(node.type, node.value, children, node.token, dict(node.metadata))
        kind = self._node_semantic_type(node)
        if kind is not None:
            self._cps_clause_value_type(rebuilt, kind)
        bound = node.metadata.get("bound_arguments")
        if bound is not None:
            replacements = {}
            for original, child in zip(node.children, children, strict=True):
                replacements[id(original)] = child
                if original.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
                    # A named argument binds its value, and the items of a spread read their source.
                    replacements[id(original.children[0])] = child.children[0]
            rebuilt.metadata["bound_arguments"] = [self._cps_clause_bound_item(item, replacements) for item in bound]
        return rebuilt

    def _cps_clause_bound_item(self, item, replacements):
        if item is None:
            return None
        source = item.metadata.get("spread_source")
        if source is None or id(source) not in replacements:
            return replacements.get(id(item), item)
        copied = ASTNode(item.type, item.value, item.children, item.token, dict(item.metadata))
        copied.metadata["spread_source"] = replacements[id(source)]
        self._cps_clause_value_type(copied, self._node_semantic_type(item))
        return copied

    def _cps_clause_value_type(self, node, kind):
        # The synthetic table is read first, so a stale entry for a reused id must not shadow this type.
        self._synthetic_node_types[self._keep_synthetic_node(node)] = kind
        self._analysis["node_types"][self._keep_synthetic_node(node)] = kind


def _short_circuit(node):
    return node.type == ASTType.COALESCE_EXPRESSION or (
        node.type == ASTType.LOGICAL_EXPRESSION and node.value in {TokenKeyword.AND, TokenKeyword.OR}
    )


def _same(statements, original):
    return len(statements) == len(original) and all(a is b for a, b in zip(statements, original, strict=True))
