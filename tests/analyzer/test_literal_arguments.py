"""Analyzer coverage for docs/examples/01-basics/07b-named-and-default-arguments.sl.

An integer literal takes a narrower int8 type that a call, return, default, field or element declares.
"""

import pytest

from src.analyzer import SemanticAnalyzer

DECLARATIONS = """class Box:
    v: int8 = -1

    fn put(self, x: int8) -> None:
        self.v := x

record Pair:
    left: int8
    right: int8 = -3

fn tiny(x: int8) -> int8:
    return x

fn second[T](first: T, x: int8) -> int8:
    return x

fn count(values: list[int8]) -> int64:
    return len(values)
"""


def _analyze(parse, body: str, functions: str = "") -> None:
    SemanticAnalyzer(parse(f"{DECLARATIONS}{functions}\nfn main() -> None:\n{body}\n")).analyze()


def _errors(parse, body: str, functions: str = "") -> list[str]:
    with pytest.raises(ExceptionGroup) as error:
        _analyze(parse, body, functions)
    return [str(item) for item in error.value.exceptions]


@pytest.mark.parametrize(
    ("body", "functions"),
    [
        ("    print(tiny(-128))", ""),
        ("    print(tiny(x=127))", ""),
        ("    print(second('a', -7))", ""),
        ("    print(count([1, -2]))", ""),
        ("    let b: Box = Box()\n    b.put(-9)", ""),
        ("    let b: Box = Box()\n    b.v := 100", ""),
        ("    let p: Pair = Pair { left: -1 }", ""),
        ("    print(low())", "\nfn low() -> int8:\n    return -128\n"),
        ("    print(fallback())", "\nfn fallback(x: int8 = -5) -> int8:\n    return x\n"),
        ("    let f: Callable[int8, int8] = lambda value: int8 -> int8 => value\n    print(f(-1))", ""),
        ("    let xs: list[int8] = [1, -2]", ""),
        ("    let xs: set[int8] = {1, -2}", ""),
        ("    let xs: map[int8, int8] = {1: -2}", ""),
        ("    let xs: tuple[int8, int8] = (1, -2)", ""),
        ("    let xs: list[Option[int8]] = [1, None]", ""),
        ("    let xs: Option[int8] = -4", ""),
    ],
)
def test_integer_literal_takes_a_declared_int8_type(parse, body, functions):
    _analyze(parse, body, functions)


@pytest.mark.parametrize(
    ("body", "functions", "message"),
    [
        ("    print(tiny(200))", "", "Value 200 out of range for int8"),
        ("    print(low())", "\nfn low() -> int8:\n    return 200\n", "Value 200 out of range for int8"),
        ("    print(f())", "\nfn f(x: int8 = -129) -> int8:\n    return x\n", "Value -129 out of range for int8"),
        ("    let p: Pair = Pair { left: 128 }", "", "Value 128 out of range for int8"),
        ("    let b: Box = Box()\n    b.v := 300", "", "Value 300 out of range for int8"),
        ("    let xs: list[int8] = [1, 200]", "", "Value 200 out of range for int8"),
        ("    print(f(5))", "\nfn f(x: byte) -> byte:\n    return x\n", "Argument 1 expects byte, got int32"),
        ("    print(f())", "\nfn f() -> byte:\n    return 5\n", "Cannot return int32 from function returning byte"),
        ("    let xs: list[byte] = [1, 2]", "", "Cannot assign list[int32] to list[byte]"),
    ],
)
def test_integer_literal_must_fit_a_declared_int8_type(parse, body, functions, message):
    assert any(message in error for error in _errors(parse, body, functions))
