"""The body of a lambda is held to its return type. See docs/examples/01-basics/07-functions.sl."""

from __future__ import annotations

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser


def messages(body: str) -> list[str]:
    lines = "".join(f"    {line}\n" for line in body.splitlines())
    source = f"fn double(x: int32) -> int32:\n    return x * 2\n\nfn main() -> None:\n{lines}"
    try:
        return SemanticAnalyzer(Parser(Lexer("lambda.sl", source.splitlines()).tokenize()).parse()).analyze()[
            "diagnostics"
        ]
    except SemanticExceptionGroup as group:
        return [str(error.message) for error in group.exceptions]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("let f = lambda s: string -> int32 => s", "Cannot return string from lambda returning int32"),
        ("let f = lambda s: string -> int32 => len(s)", "Cannot return int64 from lambda returning int32"),
        ("let f: Callable[string, int32] = lambda s => s", "Cannot return string from lambda returning int32"),
        ("let f = lambda x: int32 => x\nlet y: string = f(1)", "int32"),
        ("let f = lambda x: int32 -> None => double(x)\nlet y: int32 = f(1)", "none"),
    ],
)
def test_a_lambda_body_must_fit_the_return_type(body: str, expected: str) -> None:
    assert any(expected in message for message in messages(body))


@pytest.mark.parametrize(
    "body",
    [
        "let f = lambda x: int32 -> int64 => x",
        "let f = lambda x: int32 -> float64 => 1.5",
        "let f = lambda x: int32 -> Option[int32] => x",
        "let f = lambda x: int32 -> Option[int32] => None",
        "let f = lambda x: int32 -> None => double(x)",
        "let f: Callable[int32, None] = lambda x => double(x)",
        "let f = lambda x: int32 => x + 1\nlet y: int32 = f(1)",
        "let f = lambda x: int32 -> None => double(x)\nlet g: Callable[int32, None] = f",
        "let f = lambda x: int32 -> None => double(x)\nf := lambda x: int32 -> None => print(x)",
        "let f = lambda x: int32 => print(x)\nf(1)",
    ],
)
def test_a_fitting_or_dropped_lambda_body_is_accepted(body: str) -> None:
    assert messages(body) == []


def test_an_error_in_a_lambda_body_stays_in_the_lambda() -> None:
    # docs/examples/01-basics/07-functions.sl
    lines = [
        "fn main() -> Result[None, PipelineError]:",
        "    let f = lambda v: int32 -> bool => v",
        "    return Ok(None)",
    ]
    with pytest.raises(ExceptionGroup) as raised:
        SemanticAnalyzer(Parser(Lexer("lambda.sl", lines).tokenize(), lines).parse()).analyze()

    assert [error.line for error in raised.value.exceptions] == [2]  # type: ignore[attr-defined]


@pytest.mark.parametrize("body", ["let f = lambda n => `{n}`", "let f = lambda n => n + 1\nprint(f(1))"])
def test_a_lambda_without_a_declared_type_names_its_parameter(body: str) -> None:
    assert "Cannot infer the type of parameter 'n'" in messages(body)[0]
