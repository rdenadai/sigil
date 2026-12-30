"""Warn only when every modeled path reaches a resolved direct self call."""

from src.analyzer.contracts.names import again_name, body_name, checked_name
from src.analyzer.generators import NESTED_BODIES
from src.lexer.token import TokenKeyword
from src.linter.rules import UNCONDITIONAL_RECURSION, LintDiagnostic
from src.parser import ASTNode, ASTType


class _PossibleExit(Exception):
    """A path can finish or escape the modeled control flow before recurring."""


_UNMODELED = {
    ASTType.TRY_EXPRESSION,
    ASTType.TRY_STATEMENT,
    ASTType.HANDLE_EXPRESSION,
    ASTType.PERFORM_EXPRESSION,
    ASTType.FOR_STATEMENT,
    ASTType.LOOP_STATEMENT,
    ASTType.ABORT_EXPRESSION,
    ASTType.AWAIT_EXPRESSION,
    ASTType.ASSERT_STATEMENT,
    ASTType.COMPTIME_EXPRESSION,
    ASTType.PIPE_EXPRESSION,
}


def _first_calls(body: ASTNode, entries: set[int]) -> list[ASTNode]:
    calls = []

    def sequence(nodes: list[ASTNode]) -> bool:
        return all(falls_through(child) for child in nodes if isinstance(child, ASTNode))

    def outcomes(node: ASTNode) -> tuple[bool, bool]:
        """Which true and false paths can continue without the first self call?"""
        if node.type == ASTType.LOGICAL_EXPRESSION and node.value in (TokenKeyword.AND, TokenKeyword.OR):
            left, right = node.children
            yes, no = outcomes(left)
            if node.value == TokenKeyword.AND and yes:
                right_yes, right_no = outcomes(right)
                return right_yes, no or right_no
            if node.value == TokenKeyword.OR and no:
                right_yes, right_no = outcomes(right)
                return yes or right_yes, right_no
            return yes, no
        if node.type == ASTType.UNARY_EXPRESSION and node.value == TokenKeyword.NOT:
            yes, no = outcomes(node.children[0])
            return no, yes
        if node.type == ASTType.TERNARY_EXPRESSION:
            condition, left, right = node.children
            yes, no = outcomes(condition)
            left_yes, left_no = outcomes(left) if yes else (False, False)
            right_yes, right_no = outcomes(right) if no else (False, False)
            return left_yes or right_yes, left_no or right_no
        # Treat ordinary conditions as unknown even if they can be folded.
        possible = falls_through(node)
        return possible, possible

    def falls_through(node: ASTNode) -> bool:
        """True means some path can reach the next expression without recurring."""
        kind = node.type
        if kind in NESTED_BODIES:
            return True
        if kind in _UNMODELED:
            raise _PossibleExit
        if kind == ASTType.CONDITIONAL_STATEMENT:
            continues = False
            for arm in node.children:
                if arm.type == ASTType.ELSE_STATEMENT:
                    return sequence(arm.children) or continues
                yes, no = outcomes(arm.value)
                if yes:
                    continues |= sequence(arm.children)
                if not no:
                    return continues
            return True
        if kind == ASTType.TERNARY_EXPRESSION or (
            kind == ASTType.LOGICAL_EXPRESSION and node.value in (TokenKeyword.AND, TokenKeyword.OR)
        ):
            return any(outcomes(node))
        if kind in (ASTType.MATCH_STATEMENT, ASTType.MATCH_EXPRESSION):
            if not falls_through(node.value):
                return False
            continues = False
            for arm in node.children:
                if len(arm.children) != 2:
                    raise _PossibleExit
                continues |= falls_through(arm.children[-1])
            # Analysis already checked exhaustiveness, even without a bare wildcard.
            return continues
        if kind in (ASTType.SAFE_MEMBER_EXPRESSION, ASTType.COALESCE_EXPRESSION, ASTType.CHAINED_COMPARISON_EXPRESSION):
            required = 2 if kind == ASTType.CHAINED_COMPARISON_EXPRESSION else 1
            if not sequence(node.children[:required]):
                return False
            # The optional path can exit via try or contain the first self
            # call. The path that skips it can always continue.
            sequence(node.children[required:])
            return True
        if not sequence(node.children):
            return False
        if kind == ASTType.RETURN_STATEMENT:
            raise _PossibleExit
        if kind == ASTType.CALL_EXPRESSION:
            symbol = node.metadata.get("resolved_symbol")
            if getattr(symbol, "native_intrinsic", None) == "sigil_process_exit":
                raise _PossibleExit
            if id(getattr(symbol, "declaration", None)) in entries:
                calls.append(node)
                return False
        return True

    try:
        if not sequence(body.children):
            return calls
    except _PossibleExit:
        pass
    return []


def recursion_findings(program: list[ASTNode]) -> list[LintDiagnostic]:
    functions = {node.value.name: node for node in program if node.type == ASTType.FUNCTION_DECLARATION}
    findings = []
    for name, function in functions.items():
        if checked_name(name) != name:
            continue
        body = functions.get(body_name(name), function)
        if any(node.value.is_async or "generator_element" in node.metadata for node in (function, body)):
            continue
        entries = {id(function), id(functions.get(again_name(name), function))}
        calls = _first_calls(body, entries)
        if calls:
            line, column = min((call.token.line, call.token.column) for call in calls)
            findings.append(
                LintDiagnostic(
                    f"'{name}' has no return path without a direct recursive call",
                    UNCONDITIONAL_RECURSION,
                    line,
                    column,
                    column + len(name),
                )
            )
    return findings
