"""Types of empty literals: docs/examples/02-intermediate/08h-empty-literals.sl."""

from itertools import permutations

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.open_types import common_types
from src.analyzer.schema import SemanticError
from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    INT32,
    INT64,
    NONE,
    STRING,
    CollectionType,
    OptionType,
    SemanticType,
    TupleType,
    UnionType,
)
from src.lexer.lexer import Lexer
from src.parser import Parser


def _analyze(body: str) -> tuple[dict, list[Exception]]:
    source = f"""record Pair[A]:
    first: A
    second: A
record Bag[A]:
    items: list[A]
class Box[A]:
    item: A
    fn new(item: A):
        self.item = item
fn joined[K, V](a: map[K, V], b: map[K, V]) -> map[K, V]:
    return a
fn pick[A](a: A, b: A) -> A:
    return b
fn same[A](a: A) -> A:
    return a
fn run[T](value: T, n: int32, wide: int64, some: Option[list[string]], option: Option[int32]) -> None:
{body}
fn main() -> None:
    run(true, 1, 2, None, 3)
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
        (("({2}, [])", "({}, [1])"), "tuple[set[int32], list[int32]]"),
        (("({2}, [])", "({}, [1])", "'a'"), "Union[string, tuple[set[int32], list[int32]]]"),
        (("(n == 1 ? None : []) ?? []", "[1]"), "list[int32]"),
        (("'a'", "[1]", "[]", "true"), "Union[bool, list[int32], string]"),
        (("'a'", "option", "None"), "Union[Option[int32], string]"),
        (("None", "5"), "Option[int32]"),
        (("5", "None"), "Option[int32]"),
        (("None", "[]", "[1]"), "Option[list[int32]]"),
        (("None", "some"), "Option[list[string]]"),
        (("n == 1 ? [] : []", "[1]"), "list[int32]"),
        (("'a'", "[1]", "[]"), "Union[list[int32], string]"),
    ],
)
def test_empty_arm_takes_the_type_of_the_others(arms: tuple[str, ...], expected: str) -> None:
    values = [_match(*order) for order in permutations(arms)]
    if len(arms) == 2:
        values += [f"n == 1 ? {first} : {second}" for first, second in permutations(arms)]
    for value in values:
        result, errors = _analyze(f"    let found = {value}")
        assert not errors, value
        declaration = result["body"][6].children[-1].children[0]
        assert str(result["node_types"][id(declaration)]) == expected
        # Codegen reads the type of the literal itself.
        assert not [kind for kind in result["node_types"].values() if "Unknown" in str(kind)]


@pytest.mark.parametrize(
    ("parts", "forms"),
    [
        (("{}", "{1}"), ("pick(*)", "[*]", "Pair { * }", "[(1, *)]")),
        (("{}", "{'a': 1}"), ("pick(*)", "joined(*)", "[*]", "Pair { * }")),
        (("(1, {})", "(2, {3})"), ("pick(*)", "[*]", "Pair { * }")),
        (("[n == 1 ? [] : [], []]", "[[1]]"), ("pick(*)", "[*]", "Pair { * }")),
        (("[({2}, [])]", "[({}, [1])]"), ("pick(*)", "[*]")),
        (("n == 1 ? {} : {}", "{'a': 1}"), ("pick(*)", "joined(*)", "[*]")),
        (("some ?? []", "[]"), ("pick(*)", "[*]")),
        (("(n == 1 ? None : {}) ?? {}", "{'a': 1}"), ("pick(*)", "joined(*)", "[*]")),
        (("Bag { items: [] }", "Bag { items: [1] }"), ("pick(*)", "[*]", "Pair { * }", "[(1, *)]")),
        (("[]", "5", "['a']"), ("[*]",)),
        (("[]", "true", "['a']", "[[]]"), ("[*]",)),
    ],
)
def test_order_does_not_decide_the_type(parts: tuple[str, ...], forms: tuple[str, ...]) -> None:
    if "[[]]" in parts:
        # `[]` fits both lists here, so no order may pick one.
        for order in permutations(parts):
            assert _analyze(f"    let a = [{', '.join(order)}]")[1]
        return
    for form in forms:
        for order in permutations(parts):
            fields = [f"{name}: {part}" for name, part in zip(("first", "second"), order)]
            value = form.replace("*", ", ".join(fields if form.startswith("Pair") else order))
            if form == "[(1, *)]":
                value = f"[(1, {order[0]}), (2, {order[1]})]"
            result, errors = _analyze(f"    let a = {value}")
            assert not errors, (value, errors)
            assert not [kind for kind in result["node_types"].values() if "Unknown" in str(kind)], value


@pytest.mark.parametrize(
    "statement",
    [
        "let a: list[list[int32]] = [n == 3 ? [6] : []]",
        "let a: list[list[int32]] = [n == 3 ? [] : []]",
        "let a: list[list[string]] = [some ?? [], (n == 2 ? None : ['a']) ?? []]",
        "let a: map[string, list[int64]] = {'a': n == 2 ? [] : [1]}",
        "let a: tuple[list[int32], int32] = (n == 2 ? [] : [], 1)",
        "let a: list[Option[list[int32]]] = [n == 2 ? None : []]",
        "let a: array[list[int32], 1] = ![n == 2 ? [] : []]",
        "let a: list[tuple[list[int32], int32]] = [(n == 1 ? [] : [5], 6)]",
        "let a: map[string, tuple[list[string], int32]] = {'a': (some ?? [], 6)}",
        "let a: list[tuple[int32, tuple[list[int32], int32]]] = [(1, (n == 1 ? [] : [], 6))]",
        "let a: list[tuple[list[int32], ...]] = [(n == 1 ? [] : [], [6])]",
    ],
)
def test_declared_type_reaches_an_arm(statement: str) -> None:
    result, errors = _analyze(f"    {statement}")
    assert not errors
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
        ("let (a, b) = (1, [])", _NO_LIST),
        ("let a = Ok([])", "Cannot infer the type of 'a' from an empty literal"),
        ("let a = Box([])", "Cannot infer the type of 'a' from an empty literal"),
        ("let a = Pair { first: [], second: [] }", "Cannot infer the type of 'a' from an empty literal"),
        ("print(`{[]}`)", _NO_LIST),
        ("let a = Bag { items: [] }", "Cannot infer the type of 'a' from an empty literal"),
        ("print([])", _NO_LIST),
        ("print({})", "Cannot infer the type of '{}'"),
        ("print(same([]))", _NO_LIST),
        ("print(1 in [])", _NO_LIST),
        ("print((n == 1 ? None : []) ?? [])", _NO_LIST),
        # Two lists fit, and neither is a better guess.
        ("let a: Union[list[int32], list[string]] = []", _NO_LIST),
        # A call that returns None has no value, unlike the literal.
        ("let a = n == 1 ? print(1) : 5", "This branch of the ternary has no value"),
        ("let a = n == 1 ? 5 : print(1)", "This branch of the ternary has no value"),
        ("n == 1 ? print(1) : print(2)", "This branch of the ternary has no value"),
        # Only the real error is reported.
        ("let a = [[], [missing]]", "Undefined variable 'missing'"),
    ],
)
def test_literal_without_a_type_is_an_error(statement: str, message: str) -> None:
    _, errors = _analyze(f"    {statement}")
    assert len({error.message for error in errors}) == 1
    assert message in str(errors[0])


@pytest.mark.parametrize(
    ("literal", "example"),
    [("[]", "list[int32] = []"), ("{}", "map[string, int32] = {}"), ("![]", "array[int32, 0] = ![]")],
)
def test_help_shows_the_literal_that_has_no_type(literal: str, example: str) -> None:
    for statement in (f"let a = {literal}", f"let (a, b) = (1, {literal})"):
        _, errors = _analyze(f"    {statement}")
        assert errors[0].help == f"Give it a type, as in `let empty: {example}`"


def test_a_value_without_a_type_never_reaches_code_generation() -> None:
    lines = ["let a = None\n"]
    analyzer = SemanticAnalyzer(Parser(Lexer("open.sl", lines).tokenize(), lines).parse())
    assert analyzer.analyze()
    error = analyzer.unknown_type_error()
    assert error is not None
    assert (error.code, error.line) == ("E0373", 1)


@pytest.mark.parametrize(
    ("kinds", "common"),
    [
        ((STRING, INT32, INT64), "Union[int64, string]"),
        ((STRING, INT32, FLOAT64, INT64), "Union[float64, int64, string]"),
        ((STRING, INT32, FLOAT64), "Union[float64, string]"),
        ((STRING, INT32, FLOAT32), "Union[float32, int32, string]"),
        ((STRING, FLOAT32, INT64), "Union[float32, int64, string]"),
        ((STRING, INT64, OptionType(FLOAT64)), "Union[Option[float64], int64, string]"),
        ((STRING, INT32, OptionType(FLOAT64)), "Union[Option[float64], string]"),
        (
            (STRING, CollectionType("list", INT64), CollectionType("list", FLOAT64)),
            "Union[list[float64], list[int64], string]",
        ),
        (
            (STRING, TupleType((INT32, STRING)), TupleType((FLOAT32, STRING))),
            "Union[string, tuple[float32, string], tuple[int32, string]]",
        ),
        ((INT32, FLOAT32, INT64), "float32"),
        ((STRING, NONE, OptionType(INT32)), "Union[Option[int32], string]"),
        ((STRING, INT64, UnionType((INT32, STRING))), "Union[int64, string]"),
        ((FLOAT64, UnionType((INT32, STRING))), "Union[float64, int32, string]"),
        ((INT64, UnionType((INT32, STRING)), UnionType((INT64, STRING))), "Union[int64, string]"),
    ],
)
def test_common_type_has_no_order(kinds: tuple[SemanticType, ...], common: str) -> None:
    assert {str(common_types(order)) for order in permutations(kinds)} == {common}


@pytest.mark.parametrize(
    ("declared", "value", "kind"),
    [
        ("list[string]", "{}", "set[Unknown]"),
        ("set[int64]", "[]", "list[Unknown]"),
        ("map[string, int32]", "[]", "list[Unknown]"),
        ("list[int64]", "![]", "array[Unknown, 0]"),
    ],
)
def test_empty_literal_of_another_kind_is_an_error(declared: str, value: str, kind: str) -> None:
    _, errors = _analyze(f"    let a: {declared} = {value}")
    assert [error.message for error in errors] == [f"Cannot assign {kind} to {declared}"]


@pytest.mark.parametrize(
    "value",
    [
        "n == 1 ? [words, items, []] : [[[7]]]",
        "[[words, items, n == 1 ? None : []], [[[7]]]]",
        "[...[words, items, []], [[7]]]",
    ],
)
def test_an_empty_literal_beside_two_lists_keeps_what_is_known(value: str) -> None:
    source = f"""class C:
    pub n: int32 = 3

fn main() -> None:
    let n = 1
    let words = ['a']
    let items = [C()]
    let z = {value}
"""
    with pytest.raises((ExceptionGroup, SemanticError)):
        SemanticAnalyzer(Parser(Lexer("open.sl", source.splitlines()).tokenize()).parse()).analyze()


def test_a_spread_empty_literal_of_another_kind_is_an_error() -> None:
    _, errors = _analyze("    let a = wide_only(...([],))\nfn wide_only(a: int64) -> int64:\n    return a\n")
    assert [error.message for error in errors] == ["Argument 1 expects int64, got list[Unknown]"]


def test_a_spread_empty_literal_takes_the_type_of_the_parameter() -> None:
    result, errors = _analyze("    let a = pick(...([], [1]))\n    let b = same[list[string]](...([],))")
    assert errors == []
    kinds = {str(kind) for kind in result["node_types"].values()}
    assert "list[string]" in kinds and not any("Unknown" in kind for kind in kinds)
