"""Turn handler clause matches whose arms perform into branches before the clause is normalized."""

from itertools import count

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
        """Rewrite the matches of a clause block whose arms perform into literal branches.

        The clause lowering stages a perform in a branch, but not one in a match arm: a match value becomes a
        match statement that assigns a local, and a match statement becomes branches, which are normalized
        like any other branch.
        """
        lowered = []
        for statement in statements:
            if statement.type in _TEMPLATE_STATEMENTS:
                # An arm reaches the block only now; bind the effectful parts of its templates as the surface pass
                # does for a clause statement.
                saved = self._cps_surface_clause_depth
                self._cps_surface_clause_depth = saved + 1
                try:
                    self._cps_surface_templates(statement, lowered)
                finally:
                    self._cps_surface_clause_depth = saved
            spilled = self._cps_clause_spill_match(statement)
            if spilled is None and self._cps_clause_effectful_match(statement):
                branches = self._cps_clause_lower_matches([statement])
                spilled = None if branches[0] is statement else branches
            if spilled is not None:
                lowered.extend(self._cps_clause_value_matches(spilled))
                continue
            lowered.append(self._cps_clause_value_blocks(statement))
        return lowered

    def _cps_clause_effectful_match(self, statement):
        matched = statement.children[0] if self._cps_clause_return_match(statement) else statement
        return matched.type in {ASTType.MATCH_STATEMENT, ASTType.MATCH_EXPRESSION} and any(
            not self._handle_computation_is_pure(arm.children[-1]) for arm in matched.children
        )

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
        """Assign an effectful match that `statement` evaluates to a local first, then use the local."""
        if self._cps_clause_return_match(statement):
            return None
        path = self._cps_clause_match_path(statement)
        if not path:
            return None
        matched = statement
        for index in path:
            matched = matched.children[index]
        kind = self._node_semantic_type(matched)
        zero = self._cps_surface_zero(kind, matched)
        if zero is None:
            return None
        name = f".sigil.effect.clause.match.{next(_NAMES)}"
        declaration = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [zero], matched.token)
        arms = []
        for arm in matched.children:
            target = ASTNode(ASTType.IDENTIFIER, name, token=arm.token)
            # The assignment operator is read from its token; without one it is a plain assignment.
            assignment = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, None, [target, arm.children[-1]])
            for node in (target, assignment):
                self._cps_clause_value_type(node, kind)
            arms.append(ASTNode(arm.type, arm.value, [*arm.children[:-1], assignment], arm.token, arm.metadata))
        local = ASTNode(ASTType.IDENTIFIER, name, token=matched.token)
        for node in (zero, declaration, local):
            self._cps_clause_value_type(node, kind)
        assigned = ASTNode(ASTType.MATCH_STATEMENT, matched.value, arms, matched.token, matched.metadata)
        return [declaration, assigned, self._cps_clause_replace(statement, path, local)]

    def _cps_clause_match_path(self, node):
        """Return the child indexes from `node` to an effectful match it evaluates unconditionally.

        Moving the match ahead of its statement must not reorder effects, so only stable operands may run
        before it.
        """
        if node.type == ASTType.MATCH_EXPRESSION:
            return [] if not self._handle_computation_is_pure(node) else None
        if (
            node.type not in _EAGER
            and not (node.type == ASTType.LOGICAL_EXPRESSION and node.value not in {TokenKeyword.AND, TokenKeyword.OR})
            or any(child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for child in node.children)
            or any(node.metadata.get("bound_argument_defaults", ()))
        ):
            return None
        for index, child in enumerate(node.children):
            path = self._cps_clause_match_path(child)
            if path is not None:
                return [index, *path]
            if child.type not in _STABLE:
                return None
        return None

    def _cps_clause_replace(self, node, path, replacement):
        if not path:
            return replacement
        index = path[0]
        children = list(node.children)
        children[index] = self._cps_clause_replace(children[index], path[1:], replacement)
        rebuilt = ASTNode(node.type, node.value, children, node.token, dict(node.metadata))
        kind = self._node_semantic_type(node)
        if kind is not None:
            self._cps_clause_value_type(rebuilt, kind)
        bound = node.metadata.get("bound_arguments")
        if bound is not None:
            rebuilt.metadata["bound_arguments"] = [
                children[index] if item is node.children[index] else item for item in bound
            ]
        return rebuilt

    def _cps_clause_value_type(self, node, kind):
        # The synthetic table is read first, so a stale entry for a reused id must not shadow this type.
        self._synthetic_node_types[id(node)] = kind
        self._analysis["node_types"][id(node)] = kind


def _same(statements, original):
    return len(statements) == len(original) and all(a is b for a, b in zip(statements, original, strict=True))
