"""How deeply a program may nest."""

import json
from pathlib import Path

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.main import main
from src.parser import Parser


KINDS = ["sum", "parentheses", "sign", "ternary", "type", "method"]


def _analyze(expression: str) -> None:
    lines = [
        "fn main() -> None:",
        "    let a = 1",
        f"    let b{expression if expression[0] == ':' else ' = ' + expression}",
    ]
    SemanticAnalyzer(Parser(Lexer("deep.sl", lines).tokenize(), lines).parse()).analyze()


def _nested(kind: str, levels: int) -> str:
    return {
        "sum": " + ".join(["a"] * levels),
        "parentheses": "(" * levels + "a" + ")" * levels,
        "sign": "- " * levels + "a",
        "ternary": "a == 1 ? 1 : " * levels + "2",
        # Neither a type nor the receiver of a method is a child in the tree.
        "type": ": " + "Option[" * levels + "int32" + "]" * levels + " = None",
        "method": "'a'" + ".trim()" * levels,
    }[kind]


@pytest.mark.parametrize("kind", KINDS)
def test_hundreds_of_levels_are_accepted(kind: str) -> None:
    _analyze(_nested(kind, 500))


@pytest.mark.parametrize("kind", KINDS)
def test_code_that_nests_too_deeply_is_an_error_with_a_place(kind: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        _analyze(_nested(kind, 6000))
    (error,) = raised.value.exceptions
    assert (error.code, error.message) == ("E0415", "Source nests too deeply")
    assert error.line == 3
    assert error.column > 13


def test_the_editor_gets_the_place_of_code_that_nests_too_deeply(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "deep.sl"
    source.write_text("fn f(a: " + "Option[" * 6000 + "int32" + "]" * 6000 + ") -> None:\n    print(1)\n")
    assert main([str(source), "--check", "--format=json"]) == 0
    (diagnostic,) = json.loads(capsys.readouterr().out)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"]) == ("E0415", 1)


def test_branches_and_elements_side_by_side_are_not_deep() -> None:
    branches = [line for i in range(3000) for line in (f"    else if a == {i}:", "        print(a)")]
    lines = [
        "fn main() -> None:",
        "    let a = 1",
        f"    let b = [{'1, ' * 3000}1]",
        "    if a == 1:",
        "        print(b)",
    ]
    Parser(Lexer("long.sl", lines + branches).tokenize(), lines + branches).parse()
