"""Loops over tuples (docs/examples/02-intermediate/08b-collection-iteration-and-control-flow.sl)."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str) -> str:
    lines = source.splitlines()
    return CodeGenerator(
        SemanticAnalyzer(Parser(Lexer("loop.sl", lines).tokenize(), lines).parse()).analyze()
    ).generate()


@pytest.mark.parametrize("bindings", ["x", "i, x"])
def test_a_variadic_tuple_loop_compiles(bindings: str) -> None:
    ir_text = _generate(
        f"fn main() -> None:\n    let t: tuple[int32, ...] = (1, 2)\n    for {bindings} in t:\n"
        "        let y: int32 = x\n        print(y)\n"
    )

    assert "sigil_list_get" in ir_text


@pytest.mark.parametrize("bindings", ["x", "i, x"])
@pytest.mark.parametrize("value", ["(1, 2)", "(1, 'a')", "()"])
def test_a_fixed_tuple_is_not_iterable(value: str, bindings: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        _generate(f"fn main() -> None:\n    let t = {value}\n    for {bindings} in t:\n        print(1)\n")

    [error] = raised.value.exceptions
    assert error.code == "E0300"  # type: ignore[attr-defined]
    assert "needs a tuple[T, ...]" in str(error)
