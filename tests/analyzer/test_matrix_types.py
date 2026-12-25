"""Types of matrices, their literals and their conversions.

Coverage program: docs/examples/02-intermediate/24-matrices.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze

IMPORTS = "import std.numbers.matrix as matrix\nfrom std.numbers.matrix import MatrixError\n\n"


def errors(tmp_path: Path, source: str) -> str:
    """Return each error with its code and its help."""
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    return "\n".join(f"{error.code} {error.message} {error.help}" for error in caught.value.exceptions)  # type: ignore[attr-defined]


def body(*lines: str) -> str:
    return IMPORTS + "fn main() -> None:\n" + "".join(f"    {line}\n" for line in lines)


def fallible(*lines: str) -> str:
    lines = (*lines, "return Ok(None)")
    return IMPORTS + "fn run() -> Result[None, MatrixError]:\n" + "".join(f"    {line}\n" for line in lines)


@pytest.mark.parametrize(
    "lines",
    [
        ("let a: Matrix[float64] = m![1, 2]",),
        ("let a: Matrix = m![1.5]", "let b: Matrix[float64] = a"),
        *((f"let a: Matrix[{kind}] = m![1, 2]",) for kind in ("int8", "int32", "int64", "float32", "float64")),
        ("let a: Matrix[bool] = m![true, 1 == 2]",),
        ("let a: Option[Matrix[int8]] = m![1]",),
        ("let a: list[Matrix[int32]] = [m![1], m![2]]",),
        ("let a: map[string, Matrix[int32]] = {'a': m![1]}",),
        ("let a: tuple[Matrix[int32], int32] = (m![1], 2)",),
        ("let a: Union[string, Matrix[int32]] = m![1]",),
        ("let n: int32 = 3", "let a = m![n, 2.5]"),
        ("let a: Matrix[int32] = m![1]", "print(a == m![1])"),
        ("let a: Matrix[int32] = matrix.zeros([2])", "let b = matrix.ones[int8]([2])", "let c: Matrix[int8] = b"),
        ("let m = m![1]", "let a: Matrix[float64] = matrix.full_like(m, 2.5)"),
        ("let at = [0]", "let v: float64 = m![1].get(at)"),
        ("let m = 1", "print(m)", "print(m![1])"),
    ],
)
def test_valid_programs(tmp_path: Path, lines: tuple[str, ...]) -> None:
    analyze(tmp_path, body(*lines))


@pytest.mark.parametrize(
    ("lines", "code"),
    [
        (("let a: Matrix[string] = m!['a']",), "E0372"),
        (("let a: Matrix[int32] = m![1.5]",), "E0300"),
        (("let a = m![true]",), "E0300"),
        (("let n: int64 = 1", "let a = m![n]"), "E0300"),
        (("let n: int32 = 1", "let a: Matrix[float32] = m![n]"), "E0300"),
        (("let a = m![9007199254740993]",), "E0380"),
        (("let a: Matrix[int8] = m![300]",), "E0380"),
        (("let a: Matrix[int32] = m![1]", "let b: Matrix[float64] = a"), "E0300"),
        (("let a: Matrix[int32] = m![1]", "print(a == m![1.5])"), "E0300"),
        (("let a = {m![1]: 2}",), "E0305"),
        (("let a = {m![1]}",), "E0305"),
        (("print(len(m![1]))",), "E0"),
        (("print(m![1].len())",), "E0362"),
        (("const a = m![1]", "a.set([0], 2)"), "E0366"),
        (("let a = m![1]", "a.set([0], true)"), "E0300"),
        (("print(m![1].get([1.5]))",), "E0"),
        (("print(m![1].get(0))",), "E0"),
        (("let a = matrix.full([1], true)",), "E0300"),
        (("let m = m![1]", "print(matrix.full_like(m, true))"), "E0300"),
    ],
)
def test_invalid_programs(tmp_path: Path, lines: tuple[str, ...], code: str) -> None:
    assert code in errors(tmp_path, body(*lines))


def test_length_has_help(tmp_path: Path) -> None:
    assert "m.size()" in errors(tmp_path, body("print(m![1].len())"))


def test_a_program_may_use_the_name(tmp_path: Path) -> None:
    source = (
        "class Matrix:\n    pub n: int32\n\n    fn new(n: int32):\n        self.n = n\n\n"
        "fn main() -> None:\n    let m: Matrix = Matrix(2)\n    print(m.n)\n"
    )
    analyze(tmp_path, source)


def test_ffi_rejects_a_matrix(tmp_path: Path) -> None:
    assert "Matrix" in errors(tmp_path, "extern 'C' fn f(m: Matrix[float64]) -> int32\n")


@pytest.mark.parametrize(
    "lines",
    [
        ("let a: Matrix[int8] = try matrix.from_list([1, 2])",),
        ("let a: Matrix[float32] = try matrix.from_array(![1.5])",),
        ("let a = try matrix.from_rows([![1, 2], ![3, 4]])",),
        ("let a = try matrix.from_nested([[[1.5]]])", "let b: Matrix[float64] = a"),
        ("let a = try matrix.from_flat([], [0, 3])",),
        ("let a: list[float64] = try m![1].to_list()",),
        ("let a: list[list[float64]] = try m![[1]].to_rows()",),
        ("let a: array[float64, 1] = try m![1].to_array()",),
        ("let a: array[array[float64, 1], 2] = try m![[1], [2]].to_array()",),
        ("let a: list[array[float64, 1]] = try m![[1], [2]].to_nested()",),
        ("let a: Option[list[float64]] = try m![1].to_nested()",),
        ("let a: Result[list[float64], MatrixError] = m![1].to_nested()",),
    ],
)
def test_valid_conversions(tmp_path: Path, lines: tuple[str, ...]) -> None:
    analyze(tmp_path, fallible(*lines))


@pytest.mark.parametrize(
    ("line", "code", "text"),
    [
        ("let a = try m![1].to_array()", "E0373", "let values: array[float64, 3] = try m.to_array()"),
        ("print(try m![1].to_nested())", "E0373", "let values: list[list[float64]] = try m.to_nested()"),
        ("let a: array[int32, 1] = try m![1].to_array()", "E0307", "gives values of type float64"),
        ("let a: array[list[float64], 1] = try m![[1]].to_array()", "E0307", "to_nested"),
        ("let a: list[float64] = m![1].to_list()", "E0300", "Result[list[float64], MatrixError]"),
        ("matrix.from_list(![1])", "E0307", "matrix.from_array"),
        ("matrix.from_array([1])", "E0307", "matrix.from_list"),
        ("matrix.from_list([[1]])", "E0307", "matrix.from_nested"),
        ("matrix.from_rows([1])", "E0307", "expects rows of numbers"),
        ("matrix.from_nested(1)", "E0307", "nested lists or arrays"),
        ("matrix.from_list(['a'])", "E0307", "cannot read values of type string"),
        ("matrix.from_list[int32]([1.5])", "E0307", "cannot convert float32 values to int32"),
        ("matrix.from_list([true])", "E0307", "cannot convert bool values to float64"),
        ("matrix.from_list[int32, int32]([1])", "E0372", "expects 1 type argument"),
    ],
)
def test_invalid_conversions(tmp_path: Path, line: str, code: str, text: str) -> None:
    found = errors(tmp_path, fallible(line))
    assert code in found and text in found


def test_conversion_inside_a_generic_function_is_checked_for_each_type(tmp_path: Path) -> None:
    source = IMPORTS + (
        "fn build[T, S](values: list[S]) -> Result[Matrix[T], MatrixError]:\n    return matrix.from_list(values)\n\n"
        "fn main() -> None:\n    print(build[int32, {}]([]))\n"
    )
    analyze(tmp_path, source.format("int64"))
    assert "cannot convert float64 values to int32" in errors(tmp_path, source.format("float64"))


def test_conversions_need_no_import_of_the_error(tmp_path: Path) -> None:
    source = (
        "fn show(m: Matrix[int32]) -> None:\n    match m.to_list():\n        Ok(values) => print(values)\n"
        "        Err(error) => print(error.reason)\n"
    )
    graph, _ = analyze(tmp_path, source)
    assert "std.numbers.matrix" in graph.modules
