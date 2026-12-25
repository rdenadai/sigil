"""The names and the patterns of `for`, for docs/examples/01-basics/06b-loops-over-pairs.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser
from src.parser.schema import ParserError


def analyze(loop: str) -> None:
    source = f"""fn main() -> Result[None, PipelineError]:
    let ages = {{1: 2}}
    let pairs = [(1, 2)]
{loop}
    return Ok(None)
"""
    lines = source.splitlines()
    SemanticAnalyzer(Parser(Lexer("loop.sl", lines).tokenize(), lines).parse()).analyze()


@pytest.mark.parametrize(
    ("loop", "code", "message"),
    [
        ("    for (a, b, c) in pairs:\n        print(a)", "E0376", "Tuple pattern does not match"),
        ("    for (a, b) in [1]:\n        print(a)", "E0376", "Tuple pattern does not match"),
        ("    for (a, a) in pairs:\n        print(a)", "E0360", "'a' is bound more than once"),
        ("    for a, a in ages:\n        print(a)", "E0360", "'a' is bound more than once"),
        ("    for a, (a, _) in pairs:\n        print(a)", "E0360", "'a' already declared"),
        ("    for i, x in 0..3:\n        print(x)", "E0376", "Indexed for"),
        ("    for (a, b) in pairs:\n        invariant a > 0\n        print(b)", "E0400", "cannot name its variable"),
        ("    for a, b in ages:\n        invariant b > 0\n        print(a)", "E0400", "cannot name its variable"),
        ("    for a in ages:\n        a.len()", "E0362", "int32"),
    ],
)
def test_a_wrong_binding_has_a_clear_error(loop: str, code: str, message: str) -> None:
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        analyze(loop)
    error = raised.value.exceptions[0] if isinstance(raised.value, ExceptionGroup) else raised.value
    assert error.code == code  # type: ignore[attr-defined]
    assert message in str(error)


@pytest.mark.parametrize("names", ["a, b, c", "(a, 1)", "a.b", "[a, b]"])
def test_only_names_and_patterns_of_let_come_before_in(names: str) -> None:
    with pytest.raises((ParserError, ExceptionGroup)):
        analyze(f"    for {names} in pairs:\n        print(1)")


def test_a_pattern_hides_a_name_around_the_loop_and_can_change() -> None:
    analyze("    let a = 'text'\n    for (a, b) in pairs:\n        a += b\n    print(a.len())")
