"""The `return` of a constructor whose body is a part of a longer sequence of steps."""

from src.analyzer.types import BOOL
from src.lexer.token import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

_LOOPS = {ASTType.LOOP_STATEMENT, ASTType.FOR_STATEMENT}
_BRANCHES = {ASTType.IF_STATEMENT, ASTType.ELSE_IF_STATEMENT, ASTType.ELSE_STATEMENT}
_BLOCKS = _BRANCHES | _LOOPS | {ASTType.CATCH_CLAUSE, ASTType.CONDITIONAL_STATEMENT, ASTType.UNSAFE_BLOCK}


def _returns(node: ASTNode, *, another: bool = False) -> bool:
    """Report a `return` of the constructor, and not of a function in its body, or only one of `another` object."""
    if node.type == ASTType.RETURN_STATEMENT:
        value = node.children[0] if node.children else None
        return not another or value is not None and (value.type, value.value) != (ASTType.IDENTIFIER, "self")
    if node.type == ASTType.TRY_STATEMENT:
        return any(_returns(child, another=another) for child in (*node.value, *node.children))
    return node.type in _BLOCKS and any(_returns(child, another=another) for child in node.children)


class ConstructorReturnsCPSCodegenMixin:
    """Ends the body of one constructor, after which the bodies of the other constructors still run."""

    def _cps_without_returns(self, statements, number):
        """Return the statements of a body where a local tells that it returned, and the rest is under a test of it.

        The body with ``number`` 0 is the one of the class, whose `return` of another object ends all the steps. A
        parent has no such `return`: what it returns is not used.
        """
        if number == 0 and any(_returns(statement, another=True) for statement in statements):
            return statements
        if statements and statements[-1].type == ASTType.RETURN_STATEMENT:
            statements = statements[:-1]
        if not any(map(_returns, statements)):
            return statements
        name = f".sigil.constructor.{number}.returned"
        declared = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [self._cps_flag("false")])
        self._cps_surface_type(declared, BOOL)
        return [declared, *self._cps_guard_returns(statements, name, in_loop=False)]

    def _cps_flag(self, value):
        node = ASTNode(ASTType.BOOLEAN_LITERAL, value)
        self._cps_surface_type(node, BOOL)
        return node

    def _cps_returned(self, name):
        node = ASTNode(ASTType.IDENTIFIER, name)
        self._cps_surface_type(node, BOOL)
        return node

    def _cps_guard_returns(self, statements, name, *, in_loop):
        guarded = []
        for index, statement in enumerate(statements):
            if statement.type == ASTType.RETURN_STATEMENT:
                assigned = ASTNode(
                    ASTType.ASSIGNMENT_EXPRESSION, None, [self._cps_returned(name), self._cps_flag("true")]
                )
                self._cps_surface_type(assigned, BOOL)
                return [*guarded, assigned, *([ASTNode(ASTType.BREAK_STATEMENT)] if in_loop else ())]
            if not _returns(statement):
                guarded.append(statement)
                continue
            changed = self._cps_without_inner_returns(statement, name, in_loop=in_loop)
            guarded.append(changed)
            rest = statements[index + 1 :]
            if in_loop:
                # A `return` in a branch already left this loop, and the one in a loop here left only that one.
                if statement.type in _LOOPS:
                    guarded.append(self._cps_when(self._cps_returned(name), [ASTNode(ASTType.BREAK_STATEMENT)]))
                continue
            if rest:
                # What the test says about a type holds only in the rest.
                facts = changed.metadata.pop("narrow_after", None)
                rest = self._cps_guard_returns(rest, name, in_loop=False)
                if facts:
                    first = self._cps_copy(rest[0], rest[0].children)
                    first.metadata["narrow_before"] = [*facts, *first.metadata.get("narrow_before", ())]
                    rest[0] = first
                going_on = ASTNode(ASTType.UNARY_EXPRESSION, TokenKeyword.NOT, [self._cps_returned(name)])
                self._cps_surface_type(going_on, BOOL)
                guarded.append(self._cps_when(going_on, rest))
            return guarded
        return guarded

    @staticmethod
    def _cps_when(condition, statements):
        return ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[ASTNode(ASTType.IF_STATEMENT, condition, statements)])

    def _cps_copy(self, node, children, value=None):
        """Copy a statement: other classes, and the constructor without effects, read the original."""
        copied = ASTNode(
            node.type, node.value if value is None else value, list(children), node.token, dict(node.metadata)
        )
        kind = self._node_semantic_type(node)
        if kind is not None:
            self._cps_surface_type(copied, kind)
        return copied

    def _cps_without_inner_returns(self, node, name, *, in_loop):
        """Copy a statement, or a branch of one, without the `return` statements in it."""
        if not _returns(node):
            return node
        if node.type == ASTType.CONDITIONAL_STATEMENT:
            children = [self._cps_without_inner_returns(branch, name, in_loop=in_loop) for branch in node.children]
            return self._cps_copy(node, children)
        if node.type == ASTType.TRY_STATEMENT:
            children = [self._cps_without_inner_returns(clause, name, in_loop=in_loop) for clause in node.children]
            body = self._cps_guard_returns(node.value, name, in_loop=in_loop)
            return self._cps_copy(node, children, body)
        # The variables of a `for` and what it goes over come before its body.
        start = len(node.value) + 1 if node.type == ASTType.FOR_STATEMENT else 0
        body = self._cps_guard_returns(node.children[start:], name, in_loop=in_loop or node.type in _LOOPS)
        return self._cps_copy(node, [*node.children[:start], *body])
