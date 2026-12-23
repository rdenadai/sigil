"""Inference of generic calls inside generic bodies (docs/examples/03-advanced/20-generics.sl)."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


DECLARATIONS = """fn id[T](v: T) -> T:
    return v
fn same[X](a: X, b: X) -> X:
    return b
fn joined[A](a: list[A], b: list[A]) -> list[A]:
    return b
fn mapped[A, B](v: list[A], f: Callable[A, B]) -> list[B]:
    return []
"""


def _errors(source: str) -> list[tuple[str | None, str]]:
    lines = source.splitlines()
    try:
        SemanticAnalyzer(Parser(Lexer("inference.sl", lines).tokenize(), lines).parse()).analyze()
    except ExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]  # type: ignore[attr-defined]
    except SemanticError as error:
        return [(error.code, error.message)]
    return []


@pytest.mark.parametrize("name", ["T", "U"])
@pytest.mark.parametrize(
    ("returns", "value"),
    [
        ("list[{}]", "[id(v), id(v)]"),
        ("Option[{}]", "id(v)"),
        ("{}", "same(id(v), v)"),
        ("list[list[{}]]", "mapped([v], lambda x => [x, id(x)])"),
    ],
)
def test_an_argument_of_the_callers_parameter_decides(name: str, returns: str, value: str) -> None:
    assert _errors(DECLARATIONS + f"fn run[{name}](v: {name}) -> {returns.format(name)}:\n    return {value}\n") == []


def test_a_recursive_call_infers_the_same_parameter() -> None:
    assert (
        _errors("fn run[T](v: T, n: int32) -> list[T]:\n    return n == 0 ? [v] : run(run(v, 0).get(0), n - 1)\n") == []
    )


def test_an_open_argument_leaves_the_parameter_to_the_others() -> None:
    source = "fn main() -> None:\n    print(joined([1], []))\n    print(joined([], [2]))\n"
    assert _errors(DECLARATIONS + source) == []


@pytest.mark.parametrize(
    ("returns", "value", "error"),
    [
        ("list[T]", "id(v)", ("E0300", "Cannot return T from function returning list[T]")),
        ("T", "same(v, 3)", ("E0373", "Conflicting inference for type parameter 'X': T and int32")),
    ],
)
def test_the_callers_parameter_is_not_any_type(returns: str, value: str, error: tuple[str, str]) -> None:
    assert _errors(DECLARATIONS + f"fn run[T](v: T) -> {returns}:\n    return {value}\n") == [error]


def test_a_message_does_not_show_the_name_of_an_instance() -> None:
    [(code, message)] = _errors(DECLARATIONS + "fn main() -> None:\n    let f = mapped([1], [])\n")
    assert code in {"E0307", "E0373"} and message.isprintable()


@pytest.mark.parametrize("use", ["let g = id[{}]", "print(id[{}](1))"])
@pytest.mark.parametrize("argument", ["Nope", "list[Nope]"])
def test_an_unknown_type_argument_is_an_error(use: str, argument: str) -> None:
    source = f"fn main() -> None:\n    {use.format(argument)}\n"
    assert _errors(DECLARATIONS + source) == [("E0361", "Unknown type argument 'Nope'")]


BOX = """class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn swap[{0}](self, other: {0}) -> {0}:
        return {1}
"""


def test_a_method_parameter_hides_the_one_of_its_class() -> None:
    use = "fn main() -> None:\n    let s: string = Box[int32](1).swap('a')\n"
    assert _errors(BOX.format("T", "other") + use) == []
    assert _errors(BOX.format("T", "self.value")) == [("E0300", "Cannot return T from function returning T'")]


@pytest.mark.parametrize("name", ["T", "U"])
def test_an_override_names_its_type_parameters_freely(name: str) -> None:
    override = f"""class Text(Box[string]):
    pub override fn swap[{name}](self, other: {name}) -> {name}:
        return other
"""
    assert _errors(BOX.format("T", "other") + override) == []
    wrong = override.replace(f"other: {name}", "other: string").replace("return other", "return self.swap(other)")
    assert _errors(BOX.format("T", "other") + wrong)[0] == ("E0377", "Override 'swap' has incompatible signature")


@pytest.mark.parametrize(
    ("call", "errors"),
    [
        ("only(5)", []),
        ("first(wide, 1)", []),
        ("first(2.5, 1)", []),
        ("both(None, 'a')", []),
        ("both(5, 'a')", [("E0373", "Conflicting inference for type parameter 'T': int32 and string")]),
        ("both(None, None)", [("E0373", "Could not infer type parameter 'T'")]),
    ],
)
def test_a_plain_value_decides_an_option_last(call: str, errors: list[tuple[str, str]]) -> None:
    source = """fn only[T](b: Option[T]) -> Option[T]:
    return b
fn first[T](a: T, b: Option[T]) -> T:
    return a
fn both[T](a: Option[T], b: Option[T]) -> int32:
    return 1
fn main() -> None:
    let wide: int64 = 5
"""
    assert _errors(f"{source}    let value = {call}\n") == errors


def test_the_expected_type_comes_before_a_plain_value() -> None:
    source = "fn only[T](b: Option[T]) -> Option[T]:\n    return b\n"
    assert _errors(source + "fn main() -> None:\n    let value: Option[int64] = only(5)\n") == []
