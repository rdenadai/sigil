"""Loops over tuples (docs/examples/02-intermediate/08b-collection-iteration-and-control-flow.sl)."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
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

    assert '.sigil.list.get.int32' in ir_text


@pytest.mark.parametrize("bindings", ["x", "i, x"])
@pytest.mark.parametrize("value", ["(1, 2)", "(1, 'a')", "()"])
def test_a_fixed_tuple_is_not_iterable(value: str, bindings: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        _generate(f"fn main() -> None:\n    let t = {value}\n    for {bindings} in t:\n        print(1)\n")

    [error] = raised.value.exceptions
    assert error.code == "E0300"  # type: ignore[attr-defined]
    assert "needs a tuple[T, ...]" in str(error)


@pytest.mark.parametrize("element", ["complex", "T"])
@pytest.mark.parametrize(
    ("returns", "body"),
    [
        ("Iterator[{}]", "yield from t"),
        ("None", "let cursor = iter(t)"),
        ("None", "let cursor = take(t, 1)"),
        ("Result[int32, PipelineError]", "return t |> reduce(0, lambda a, v => a + 1)"),
    ],
)
def test_a_tuple_of_complex_values_is_not_a_source(element: str, returns: str, body: str) -> None:
    # docs/examples/02-intermediate/08b-collection-iteration-and-control-flow.sl
    parameters = "[T]" if element == "T" else ""
    source = f"""fn read{parameters}(t: tuple[{element}, ...]) -> {returns.format(element)}:
    {body}
fn main() -> None:
    let t: tuple[complex, ...] = (complex(1.0, 2.0), complex(3.0, 4.0))
    let result = read(t)
"""
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        _generate(source)
    [error] = getattr(raised.value, "exceptions", [raised.value])
    assert (error.code, error.message) == ("E0381", "Complex values are not supported as collection elements")


@pytest.mark.parametrize("effects", ["", " & {Ask}"])
@pytest.mark.parametrize("kind", ["list[int32]", "set[int32]", "tuple[int32, ...]", "array[int32, 2]"])
def test_a_loop_counts_as_len_does(kind: str, effects: str) -> None:
    # A counter of 32 bits would leave out the end of a very long list.
    ir_text = _generate(
        f"effect Ask:\n    fn ask() -> int32:\n        ...\n\nfn last(items: {kind}) -> int64{effects}:\n"
        f"    let found: int64 = 0\n    for i, x in items:\n        found := i\n"
        f"        print({'perform Ask.ask()' if effects else 'x'})\n    return found\n\nfn main() -> None:\n    print(1)\n"
    )

    assert "trunc i64" not in ir_text and "sext i32" not in ir_text
