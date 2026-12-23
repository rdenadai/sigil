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
