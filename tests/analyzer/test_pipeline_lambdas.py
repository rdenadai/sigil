"""Lambdas in pipeline stages take their types from the source (docs/examples/04-expert/27b-pipeline-stages.sl)."""

import pytest

from conftest import find_all
from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import ASTType, Parser


def _analyze(expression: str) -> dict:
    lines = [
        "fn main() -> Result[None, PipelineError]:",
        "    let ages: map[string, int32] = {'a': 1}",
        f"    let result = {expression}",
        "    return Ok(None)",
    ]
    return SemanticAnalyzer(Parser(Lexer("stage.sl", lines).tokenize(), lines).parse()).analyze()


@pytest.mark.parametrize(
    ("expression", "signatures"),
    [
        ("[1] |> transform(lambda v => v * 2)", ["Callable[int32, int32]"]),
        ("transform([1], lambda v => `{v}`)", ["Callable[int32, string]"]),
        ("[1] |> filter(lambda v => v > 1)", ["Callable[int32, bool]"]),
        ("range(3) |> reduce('', lambda a, v => a)", ["Callable[string, int32, string]"]),
        ("[1] |> each(lambda v => v)", ["Callable[int32, none]"]),
        ("'ab' |> skip(1) |> transform(lambda c => c)", ["Callable[char, char]"]),
        (
            "ages |> filter(lambda e => e.value > 1) |> transform(lambda e => e.key) |> transform(lambda k => len(k))",
            [
                "Callable[Entry[string, int32], bool]",
                "Callable[Entry[string, int32], string]",
                "Callable[string, int64]",
            ],
        ),
        ("[1] |> transform(lambda v: int32 -> int64 => v)", ["Callable[int32, int64]"]),
    ],
)
def test_a_stage_types_its_lambda(expression: str, signatures: list[str]) -> None:
    result = _analyze(expression)

    lambdas = [node for item in result["body"] for node in find_all(item, ASTType.LAMBDA_EXPRESSION)]
    types = [result["node_types"][id(node)] for node in lambdas]
    found = {f"Callable[{', '.join(map(str, (*kind.parameters, kind.returns)))}]" for kind in types}
    assert found == set(signatures)


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ("[1] |> transform(lambda v: string => v)", "E0307"),
        ("[1] |> filter(lambda v: int64 => v > 1)", "E0307"),
        ("[1] |> transform(lambda a, b => a)", "E0307"),
        ("[1] |> transform(lambda => 1)", "E0307"),
        ("[1] |> transform(lambda v => print(v))", "E0307"),
        ("[1] |> filter(lambda v => v)", "E0300"),
        ("[1] |> reduce(0, lambda a, v => 'x')", "E0300"),
        ("3 |> transform(lambda v => v + 1)", "E0307"),
        ("[1] |> transform(lambda v => missing(v))", "E0361"),
        ("any([1]) |> transform(lambda v => v + 1)", "E0307"),
    ],
)
def test_a_wrong_lambda_is_one_error(expression: str, code: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        _analyze(expression)

    assert [error.code for error in raised.value.exceptions] == [code]  # type: ignore[attr-defined]
