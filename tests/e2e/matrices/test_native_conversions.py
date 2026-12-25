"""Matrices from lists and arrays, and back: every conversion copies, and explains what does not fit.

Coverage program: docs/examples/02-intermediate/24-matrices.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP
IMPORTS = "import std.numbers.matrix as matrix\nfrom std.numbers.matrix import MatrixError\n\n"


def check(tmp_path: Path, body: str, expected: str, before: str = "") -> None:
    lines = "".join(f"    {line}\n" for line in body.strip().splitlines())
    source = f"{IMPORTS}{before}\nfn run() -> Result[None, MatrixError]:\n{lines}    return Ok(None)\n\n"
    run_with_asan(tmp_path, source + "fn main() -> None:\n    print(run())\n", expected + "Ok(None)\n")


@pytest.mark.parametrize(
    ("kind", "values", "text"),
    [
        ("bool", "true, false", "[true, false]"),
        ("int8", "-128, 127", "[-128, 127]"),
        ("int32", "-2147483648, 7", "[-2147483648, 7]"),
        ("int64", "9223372036854775807, 7", "[9223372036854775807, 7]"),
        ("float32", "0.1, 2.5", "[0.1, 2.5]"),
        ("float64", "0.1, 1e300", "[0.1, 1e+300]"),
    ],
)
def test_lists_and_arrays_round_trip_in_every_element_type(tmp_path: Path, kind: str, values: str, text: str) -> None:
    check(
        tmp_path,
        f"""
let source: list[{kind}] = [{values}]
let fixed: array[{kind}, 2] = ![{values}]
let a: Matrix[{kind}] = try matrix.from_list(source)
let b: Matrix[{kind}] = try matrix.from_array(fixed)
print(a == b)
let items: list[{kind}] = try a.to_list()
print(items == source)
let same: array[{kind}, 2] = try b.to_array()
print(same == fixed)
source.set(0, source.get(1))
fixed.set(0, fixed.get(1))
items.set(0, items.get(1))
same.set(0, same.get(1))
print(a)
print(b)
a.set([0], a.get([1]))
print(try b.to_flat_list())
""",
        f"true\ntrue\ntrue\n{text}\n{text}\n{text}\n",
    )


def test_integers_convert_when_they_are_exact(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let small: list[byte] = [byte(0), byte(255)]
print(try matrix.from_list(small))
let wide: list[int64] = [9007199254740992, -9007199254740994]
print(try matrix.from_list(wide))
wide.append(9007199254740993)
print(matrix.from_list(wide))
print(matrix.from_list[float32]([16777216, 16777217]))
print(matrix.from_list[int8]([-128, 128]))
print(matrix.from_list[int32]([2147483648]))
print(try matrix.from_list[int64]([1, 2]))
let singles: list[float32] = [0.5]
print(try matrix.from_list(singles))
""",
        "[0, 255]\n[9007199254740992, -9007199254740994]\n"
        "Err(MatrixError { reason: Conversion, message: matrix.from_list: the value 9007199254740993 at [2] has no exact float64 })\n"
        "Err(MatrixError { reason: Conversion, message: matrix.from_list: the value 16777217 at [1] has no exact float32 })\n"
        "Err(MatrixError { reason: Conversion, message: matrix.from_list: the value 128 at [1] has no exact int8 })\n"
        "Err(MatrixError { reason: Conversion, message: matrix.from_list: the value 2147483648 at [0] has no exact int32 })\n"
        "[1, 2]\n[0.5]\n",
    )


def test_nested_lists_and_arrays(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let cube: Matrix[int32] = m![[[1, 2], [3, 4]], [[5, 6], [7, 8]]]
let lists: list[list[list[int32]]] = try cube.to_nested()
let arrays: array[array[array[int32, 2], 2], 2] = try cube.to_array()
let mixed: array[list[array[int32, 2]], 2] = try cube.to_nested()
print(depth(try cube.to_nested()))
print(mixed)
let first: Matrix[int32] = try matrix.from_nested(lists)
let second: Matrix[int32] = try matrix.from_nested(arrays)
let third: Matrix[int32] = try matrix.from_nested(mixed)
print(first == cube and second == cube and third == cube)
lists.get(0).get(0).set(0, 100)
mixed.get(1).append(![9, 9])
print(cube.get([0, 0, 0]))
print(matrix.from_nested(mixed))
let table: Matrix[int32] = m![[1, 2], [3, 4]]
print(try matrix.from_rows[int8](try table.to_rows()))
print(try as_list(table))
let flags: Matrix[bool] = m![[true]]
print(try as_list(flags))
""",
        "2\n[[[1, 2], [3, 4]], [[5, 6], [7, 8]]]\ntrue\n1\n"
        "Err(MatrixError { reason: Ragged, message: matrix.from_nested: the row at [1] has length 3, but the first row"
        " has length 2 })\n[[1, 2],\n [3, 4]]\n[[1, 2], [3, 4]]\n[[true]]\n",
        "fn depth(values: list[list[list[int32]]]) -> int64:\n    return values.len()\n\n"
        "fn as_list[T](m: Matrix[T]) -> Result[list[list[T]], MatrixError]:\n"
        "    let out: list[list[T]] = try m.to_nested()\n    return Ok(out)\n",
    )


def test_rank_and_length_must_match(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let table = m![[1, 2], [3, 4]]
print(table.to_list())
print(m![1].to_rows())
print(matrix.scalar(1.0).to_list())
let two: Result[array[float64, 2], MatrixError] = m![1, 2, 3].to_array()
print(two)
let deep: Result[list[list[float64]], MatrixError] = m![1].to_nested()
print(deep)
let wide: Result[array[array[float64, 3], 2], MatrixError] = table.to_array()
print(wide)
""",
        "Err(MatrixError { reason: Rank, message: matrix.to_list: needs 1 dimension, but the shape is [2, 2] })\n"
        "Err(MatrixError { reason: Rank, message: matrix.to_rows: needs 2 dimensions, but the shape is [1] })\n"
        "Err(MatrixError { reason: Rank, message: matrix.to_list: needs 1 dimension, but the shape is [] })\n"
        "Err(MatrixError { reason: Length, message: matrix.to_array: the array of dimension 0 has length 2, but the"
        " shape is [3] })\n"
        "Err(MatrixError { reason: Rank, message: matrix.to_nested: needs 2 dimensions, but the shape is [1] })\n"
        "Err(MatrixError { reason: Length, message: matrix.to_array: the array of dimension 1 has length 3, but the"
        " shape is [2, 2] })\n",
    )


def test_a_flat_list_and_a_shape_describe_every_matrix(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let shapes: list[list[int64]] = [[0, 3], [2, 0, 4], [], [2, 1, 3], [6], [0]]
for shape in shapes:
    let size: int64 = 1
    for length in shape:
        size *= length
    let m = matrix.full(shape, 1.5)
    if size > 1:
        m.set(m.shape().get(0) == 6 ? [5] : [1, 0, 2], 7.0)
    let again: Matrix[float64] = try matrix.from_flat(try m.to_flat_list(), m.shape())
    print(`{again.shape()} {again == m}`)
print(matrix.from_flat([1.5], [2]))
print(matrix.from_flat([], []))
print(matrix.from_flat(![1.5, 2.5], [-1, 2]))
print(matrix.from_flat([1], [4294967296, 4294967296]))
print(matrix.from_flat[int8]([1, 300], [2]))
""",
        "[0, 3] true\n[2, 0, 4] true\n[] true\n[2, 1, 3] true\n[6] true\n[0] true\n"
        "Err(MatrixError { reason: Length, message: matrix.from_flat: the length is 1, but the shape [2] holds 2"
        " elements })\n"
        "Err(MatrixError { reason: Length, message: matrix.from_flat: the length is 0, but the shape [] holds 1"
        " element })\n"
        "Err(MatrixError { reason: Shape, message: matrix.from_flat: dimension 0 is negative in the shape [-1, 2] })\n"
        "Err(MatrixError { reason: Size, message: matrix.from_flat: too many elements for the shape [4294967296,"
        " 4294967296] })\n"
        "Err(MatrixError { reason: Conversion, message: matrix.from_flat: the value 300 at [1] has no exact int8 })\n",
    )


def test_empty_values(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
print(try matrix.from_list([]))
print((try matrix.from_rows([[], []])).shape())
let rows: list[list[int32]] = []
print((try matrix.from_rows[int32](rows)).shape())
let nothing: array[int32, 0] = try matrix.zeros[int32]([0]).to_array()
print(nothing)
print((try matrix.zeros([0, 3]).to_rows()).len())
print(try matrix.zeros([2, 0]).to_rows())
""",
        "[]\n[2, 0]\n[0, 0]\n[]\n0\n[[], []]\n",
    )


def test_a_target_type_comes_from_fields_arguments_and_returns(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let m: Matrix[float32] = m![1.5, 2.5]
print(try fixed(m))
print(Point { at: try m.to_array() })
print(Holder(try m.to_array()).values)
let maybe: Option[list[float32]] = try m.to_nested()
print(maybe)
let _ = m.to_list()
let ok = match matrix.from_list[int32]([4, 5]):
    Ok(value) => value
    Err(_) => m![0]
print(ok)
""",
        "[1.5, 2.5]\nPoint { at: [1.5, 2.5] }\n[1.5, 2.5]\n[1.5, 2.5]\n[4, 5]\n",
        "record Point:\n    at: array[float32, 2]\n\n"
        "class Holder:\n    pub values: array[float32, 2]\n\n    fn new(values: array[float32, 2]):\n"
        "        self.values = values\n\n"
        "fn fixed(m: Matrix[float32]) -> Result[array[float32, 2], MatrixError]:\n    return m.to_array()\n",
    )


def test_conversions_without_an_import(tmp_path: Path) -> None:
    source = (
        "fn show(m: Matrix[bool]) -> None:\n    match m.to_list():\n        Ok(values) => print(values)\n"
        "        Err(error) => print(`{error.reason}: {error.message}`)\n\n"
        "fn main() -> None:\n    show(m![true, false])\n    show(m![[true]])\n"
    )
    run_with_asan(tmp_path, source, "[true, false]\nRank: matrix.to_list: needs 1 dimension, but the shape is [1, 1]\n")
