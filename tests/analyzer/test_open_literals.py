"""Types of empty literals: docs/examples/02-intermediate/08h-empty-literals.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer.lexer import Lexer
from src.parser import Parser


def _analyze(body: str) -> tuple[dict, list[Exception]]:
    source = f"""fn pick[A](a: A, b: A) -> A:
    return b
fn same[A](a: A) -> A:
    return a
fn run[T](value: T, n: int32, wide: int64, some: Option[list[string]]) -> None:
{body}
fn main() -> None:
    run(true, 1, 2, None)
"""
    lines = source.splitlines(True)
    analyzer = SemanticAnalyzer(Parser(Lexer("open.sl", lines).tokenize(), lines).parse())
    try:
        return analyzer.analyze(), []
    except ExceptionGroup as group:
        return {}, list(group.exceptions)


def _match(*arms: str) -> str:
    patterns = [*(str(index) for index in range(1, len(arms))), "_"]
    return "match n:\n" + "".join(f"        {name} => {arm}\n" for name, arm in zip(patterns, arms, strict=True))


@pytest.mark.parametrize(
    ("arms", "expected"),
    [
        (("[1]", "[]"), "list[int32]"),
        (("[]", "[1]"), "list[int32]"),
        (("{}", "{'a': 1}"), "map[string, int32]"),
        (("{'a'}", "{}"), "set[string]"),
        (("[value]", "[]"), "list[T]"),
        (("[wide]", "[1]"), "list[int64]"),
        (("[]", "[1]", "[wide]"), "list[int64]"),
        (("[[]]", "[[1]]"), "list[list[int32]]"),
        (("{'a': []}", "{'a': ['b']}"), "map[string, list[string]]"),
        (("![[]]", "![[1]]"), "array[list[int32], 1]"),
        (("(1, [])", "(2, ['a'])"), "tuple[int32, list[string]]"),
        (("None", "5"), "Option[int32]"),
        (("5", "None"), "Option[int32]"),
        (("None", "[]", "[1]"), "Option[list[int32]]"),
        (("None", "some"), "Option[list[string]]"),
        (("n == 1 ? [] : []", "[1]"), "list[int32]"),
        (("'a'", "[1]", "[]"), "Union[list[int32], string]"),
    ],
)
def test_empty_arm_takes_the_type_of_the_others(arms: tuple[str, ...], expected: str) -> None:
    values = [_match(*arms)]
    if len(arms) == 2:
        values.append(f"n == 1 ? {arms[0]} : {arms[1]}")
    for value in values:
        result, errors = _analyze(f"    let found = {value}")
        assert not errors, value
        declaration = result["body"][2].children[-1].children[0]
        assert str(result["node_types"][id(declaration)]) == expected
        # Codegen reads the type of the literal itself.
        assert not [kind for kind in result["node_types"].values() if "Unknown" in str(kind)]


@pytest.mark.parametrize(
    "statement",
    [
        "print([[1], []])",
        "print([[], [1]])",
        "print([{}, {'a': 1}])",
        "print({'a': [], 'b': [1]})",
        "print([...[], 1])",
        "print([[1], ...[[]]])",
        "print(pick([1], []))",
        "print(pick([], [1]))",
        "print(pick((1, []), (2, [3])))",
        "print([1] == [])",
        "print(some ?? [])",
        "print((n == 1 ? None : []) ?? [1])",
        "print((n == 1 ? None : []) ?? (n == 1 ? None : []) ?? [1])",
    ],
)
def test_empty_literal_takes_the_type_around_it(statement: str) -> None:
    result, errors = _analyze(f"    {statement}")
    assert not errors
    assert not [kind for kind in result["node_types"].values() if "Unknown" in str(kind)]


_NO_LIST = "Cannot infer the type of '[]'"


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("let a = []", "Cannot infer the type of 'a' from an empty literal"),
        ("let a = [[], []]", "Cannot infer the type of 'a' from an empty literal"),
        ("let a = n == 1 ? {} : {}", "Cannot infer the type of 'a' from an empty literal"),
        ("let a = " + _match("[]", "[]"), "Cannot infer the type of 'a' from an empty literal"),
        ("let a = " + _match("None", "[]"), "Cannot infer the type of 'a' from an empty literal"),
        ("let a = " + _match("None", "None"), "Every arm of the match is None"),
        ("let a = n == 1 ? None : None", "Ternary result cannot be none"),
        ("print([])", _NO_LIST),
        ("print({})", "Cannot infer the type of '{}'"),
        ("print(same([]))", _NO_LIST),
        ("print(1 in [])", _NO_LIST),
        ("print((n == 1 ? None : []) ?? [])", _NO_LIST),
        # Two lists fit, and neither is a better guess.
        ("let a: Union[list[int32], list[string]] = []", _NO_LIST),
        # A call that returns None has no value, unlike the literal.
        ("let a = n == 1 ? print(1) : 5", "Union-valued ternaries"),
        # Only the real error is reported.
        ("let a = [[], [missing]]", "Undefined variable 'missing'"),
    ],
)
def test_literal_without_a_type_is_an_error(statement: str, message: str) -> None:
    _, errors = _analyze(f"    {statement}")
    assert len(errors) == 1
    assert message in str(errors[0])
