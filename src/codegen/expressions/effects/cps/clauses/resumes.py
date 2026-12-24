"""Bind resumes nested in handler clause expressions before their statement.

Clause lowering stages the code around a `resume` that is a statement, a
binding initializer, or a returned value. A resume inside a larger expression,
such as `total := total + resume 1`, is first bound to a local. An operand
evaluated before the resume is bound too, unless it only reads literals and
locals of the clause: the resumed computation may run this handler again and
change state shared with the handler, but not the locals of this clause run.
"""

from itertools import count
from operator import is_

from src.lexer import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

# Expressions that evaluate every child, left to right, before their own work.
_EAGER = {
    ASTType.BINARY_EXPRESSION,
    ASTType.UNARY_EXPRESSION,
    ASTType.TUPLE_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.MATRIX_LITERAL,
    ASTType.CALL_EXPRESSION,
}
_LITERALS = {
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.NONE_LITERAL,
}
# Logical operators that may skip an operand, and `is`, whose right side is a type.
_LAZY = {TokenKeyword.AND, TokenKeyword.OR, TokenKeyword.IS}
_DECLARATIONS = {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
_NAMES = count()


class ClauseResumeCPSCodegenMixin:
    def _cps_hoist_clause_resumes(self, nodes):
        """Rewrite every handler clause reachable from `nodes` in place."""
        pending = list(nodes)
        while pending:
            node = pending.pop()
            if node.type == ASTType.HANDLER_CLAUSE:
                node.children[:] = self._cps_hoist_resume_block(node.children, set(node.value[2]))
            nested = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
            pending.extend(child for child in (*nested, *node.children) if isinstance(child, ASTNode))

    def _cps_hoist_resume_block(self, statements, local):
        """Hoist the resumes of a block; `local` names the clause locals visible at its start."""
        local = set(local)
        hoisted = []
        for statement in statements:
            hoisted.extend(self._cps_hoist_resume_statement(statement, local))
            if statement.type in _DECLARATIONS:
                local.add(statement.value.name)
            elif statement.type == ASTType.DESTRUCTURING_DECLARATION:
                local.update(statement.metadata.get("destructuring_names", ()))
        return hoisted

    def _cps_hoist_resume_statement(self, statement, local):
        kind = statement.type
        if kind == ASTType.CONDITIONAL_STATEMENT:
            arms = [
                self._cps_rebuild(arm, children=self._cps_hoist_resume_block(arm.children, local))
                for arm in statement.children
            ]
            prefix = []
            if isinstance(arms[0].value, ASTNode) and _contains_resume(arms[0].value):
                condition = self._cps_hoist_resume_expression(arms[0].value, prefix, local)
                if condition is None:
                    return [statement]
                arms[0] = self._cps_rebuild(arms[0], value=condition)
            return [*prefix, self._cps_rebuild(statement, children=arms)]
        if kind in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
            start = len(statement.value) + 1 if kind == ASTType.FOR_STATEMENT else 0
            iterators = {item.value for item in statement.value} if kind == ASTType.FOR_STATEMENT else set()
            body = self._cps_hoist_resume_block(statement.children[start:], local | iterators)
            head, prefix = list(statement.children[:start]), []
            if head:
                iterable = self._cps_hoist_resume_expression(head[-1], prefix, local)
                if iterable is None:
                    return [statement]
                head[-1] = iterable
            return [*prefix, self._cps_rebuild(statement, children=[*head, *body])]
        if kind == ASTType.MATCH_STATEMENT:
            prefix = []
            subject = self._cps_hoist_resume_expression(statement.value, prefix, local)
            if subject is None:
                return [statement]
            arms = [self._cps_hoist_resume_arm(arm, local) for arm in statement.children]
            return [*prefix, self._cps_rebuild(statement, value=subject, children=arms)]
        if not statement.children:
            return [statement]
        if (
            kind in _DECLARATIONS | {ASTType.RETURN_STATEMENT}
            and statement.children[0].type == ASTType.RESUME_EXPRESSION
        ):
            # Already a staged form: only the argument of the resume may need binding.
            return self._cps_hoist_resume_operands(statement, statement.children[0], 0, local)
        if kind in _DECLARATIONS | {ASTType.RETURN_STATEMENT, ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}:
            return self._cps_hoist_resume_operands(statement, statement, 0, local)
        if kind == ASTType.ASSIGNMENT_EXPRESSION:
            return self._cps_hoist_resume_operands(statement, statement, 1, local)
        if kind == ASTType.CALL_EXPRESSION and _contains_resume(statement):
            prefix = []
            replaced = self._cps_hoist_resume_expression(statement, prefix, local)
            return [statement] if replaced is None else [*prefix, replaced]
        if (
            kind == ASTType.CLASS_MEMBER_ACCESS
            and statement.value in local
            and len(statement.children) == 1
            and statement.children[0].type == ASTType.CALL_EXPRESSION
            and _contains_resume(statement)
        ):
            # A method call on a clause local: the resume cannot rebind its receiver.
            prefix = []
            call = self._cps_hoist_resume_expression(statement.children[0], prefix, local)
            return [statement] if call is None else [*prefix, self._cps_rebuild(statement, children=[call])]
        return [statement]

    def _cps_hoist_resume_arm(self, arm, local):
        """Give an arm that uses the value of a resume a block of steps that binds it first."""
        action = arm.children[-1]
        if not _contains_resume(action):
            return arm
        steps = self._cps_hoist_resume_statement(action, local)
        if len(steps) == 1:
            return arm
        block = self._cps_clause_arm_block(steps, arm.token)
        return self._cps_rebuild(arm, children=[*arm.children[:-1], block])

    def _cps_hoist_resume_operands(self, statement, owner, start, local):
        """Bind the resumes among the children of `owner` from `start`; `owner` is `statement` or its first child."""
        if not any(_contains_resume(operand) for operand in owner.children[start:]):
            return [statement]
        prefix = []
        rewritten = self._cps_hoist_resume_children(owner.children[start:], prefix, local)
        if rewritten is None:
            return [statement]
        updated = self._cps_rebuild(owner, children=[*owner.children[:start], *rewritten])
        if owner is statement:
            return [*prefix, updated]
        return [*prefix, self._cps_rebuild(statement, children=[updated, *statement.children[1:]])]

    def _cps_hoist_resume_children(self, children, prefix, local):
        last = max((index for index, child in enumerate(children) if _contains_resume(child)), default=-1)
        rewritten = []
        for index, child in enumerate(children):
            if _contains_resume(child):
                child = self._cps_hoist_resume_expression(child, prefix, local)
                if child is None:
                    return None
            elif index < last and not _stable(child, local):
                child = self._cps_hoist_bind(child, "operand", prefix)
            rewritten.append(child)
        return rewritten

    def _cps_hoist_resume_expression(self, expression, prefix, local):
        """Return `expression` with its resumes bound in `prefix`, or None when its order is not eager."""
        if not _contains_resume(expression):
            return expression
        if expression.type == ASTType.RESUME_EXPRESSION:
            arguments = self._cps_hoist_resume_children(expression.children, prefix, local)
            if arguments is None:
                return None
            return self._cps_hoist_bind(self._cps_rebuild(expression, children=arguments), "resumed", prefix)
        if expression.type == ASTType.TERNARY_EXPRESSION and not any(map(_contains_resume, expression.children[1:])):
            condition = self._cps_hoist_resume_expression(expression.children[0], prefix, local)
            if condition is None:
                return None
            return self._cps_rebuild(expression, children=[condition, *expression.children[1:]])
        if (
            expression.type not in _EAGER
            and not (expression.type == ASTType.LOGICAL_EXPRESSION and expression.value not in _LAZY)
            or any(child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for child in expression.children)
            or any(expression.metadata.get("bound_argument_defaults", ()))
        ):
            return None
        children = self._cps_hoist_resume_children(expression.children, prefix, local)
        if children is None:
            return None
        rebuilt = self._cps_rebuild(expression, children=children)
        bound = expression.metadata.get("bound_arguments")
        if bound is not None:
            replacements = dict(zip(map(id, expression.children), children, strict=True))
            rebuilt.metadata["bound_arguments"] = [replacements.get(id(item), item) for item in bound]
        return rebuilt

    def _cps_hoist_bind(self, expression, role, prefix):
        kind = self._node_semantic_type(expression)
        name = f".sigil.effect.clause.{role}.{next(_NAMES)}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
        # Registered with the analysis, not as synthetic nodes: the rewrite outlives any one emission.
        self._analysis["node_types"][self._keep_synthetic_node(binding)] = kind
        self._analysis["node_types"][self._keep_synthetic_node(identifier)] = kind
        prefix.append(binding)
        return identifier

    def _cps_rebuild(self, node, *, value=None, children=None):
        children = node.children if children is None else children
        if value is None and len(children) == len(node.children) and all(map(is_, children, node.children)):
            return node
        rebuilt = ASTNode(
            node.type, node.value if value is None else value, list(children), node.token, dict(node.metadata)
        )
        kind = self._node_semantic_type(node)
        if kind is not None:
            self._analysis["node_types"][self._keep_synthetic_node(rebuilt)] = kind
        return rebuilt


def _contains_resume(node):
    """Report a resume of this clause; nested handlers and lambdas own theirs."""
    pending = [node]
    while pending:
        current = pending.pop()
        if current.type == ASTType.RESUME_EXPRESSION:
            return True
        if current.type in {ASTType.HANDLE_EXPRESSION, ASTType.LAMBDA_EXPRESSION}:
            continue
        nested = current.value if isinstance(current.value, (list, tuple)) else (current.value,)
        pending.extend(child for child in (*nested, *current.children) if isinstance(child, ASTNode))
    return False


def _stable(node, local):
    """Report an operand whose value a resume cannot change: literals and clause locals combined by operators."""
    if node.type in _LITERALS:
        return True
    if node.type == ASTType.IDENTIFIER:
        return node.value in local
    return node.type in {ASTType.BINARY_EXPRESSION, ASTType.UNARY_EXPRESSION} and all(
        _stable(child, local) for child in node.children
    )
