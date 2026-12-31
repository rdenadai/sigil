"""Check `Matrix[byte]` in the compiler written in Sigil, with AddressSanitizer.

Coverage program: docs/examples/02-intermediate/24f-byte-matrices.sl.
"""

import random
import subprocess
from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run

_HEADER = """import std.numbers.matrix as matrix

fn main() -> Result[None, Error]:
"""


def _error(reason: str, message: str) -> str:
    return f"Err(MatrixError {{ reason: {reason}, message: {message} }})"


def _run(native_codegen: Path, tmp_path: Path, body: str, header: str = _HEADER) -> subprocess.CompletedProcess[str]:
    lines = "".join(f"    {line}\n" for line in body.strip("\n").splitlines())
    (tmp_path / "main.sl").write_text(f"{header}{lines}    return Ok(None)\n", encoding="utf-8")
    return build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))


def _check(native_codegen: Path, tmp_path: Path, body: str, expected: list[str], header: str = _HEADER) -> None:
    result = _run(native_codegen, tmp_path, body, header)
    assert (result.returncode, result.stderr) == (0, ""), result.stderr
    assert result.stdout.splitlines() == expected


@pytest.mark.e2e
def test_construction_elements_and_text(native_codegen: Path, tmp_path: Path) -> None:
    _check(
        native_codegen,
        tmp_path,
        """
let edges: Matrix[byte] = m![0, 1, 254, 255]
print(edges)
print(edges.dtype())
let high: byte = 254
let made: Matrix[byte] = m![high, b'a', 255]
print(made)
print(matrix.zeros[byte]([2]))
print(matrix.ones[byte]([2]))
print(matrix.full[byte]([2], 255))
print(matrix.scalar[byte](255))
print(matrix.eye[byte](2))
print(matrix.arange[byte](250, 255, 2))
print(matrix.zeros_like(edges))
let listed: list[byte] = [0, 255]
let inferred = try matrix.from_list(listed)
print(inferred.dtype())
let kept: Matrix[byte] = try matrix.from_list(listed)
print(kept)
let numbers: list[int64] = [1, 255]
let narrowed: Matrix[byte] = try matrix.from_flat(numbers, [1, 2])
print(narrowed)
let nested: Matrix[byte] = try matrix.from_nested([[1, 2], [3, 4]])
print(nested.to_rows())
let element: byte = edges.get([3])
print(element)
edges.set([0], 255)
edges.set([1], high)
print(edges.to_list())
print(edges == edges.copy())
print(matrix.zeros[byte]([0, 3]))
let many = matrix.full[byte]([1001], 9)
print(many)
""",
        [
            "[0, 1, 254, 255]",
            "byte",
            "[254, 97, 255]",
            "[0, 0]",
            "[1, 1]",
            "[255, 255]",
            "255",
            "[[1, 0],",
            " [0, 1]]",
            "[250, 252, 254]",
            "[0, 0, 0, 0]",
            "float64",
            "[0, 255]",
            "[[1, 255]]",
            "Ok([[1, 2], [3, 4]])",
            "255",
            "Ok([255, 254, 254, 255])",
            "true",
            "[]",
            "[9, 9, 9, ..., 9, 9, 9]",
        ],
    )


@pytest.mark.e2e
def test_arithmetic_broadcasting_and_selection(native_codegen: Path, tmp_path: Path) -> None:
    _check(
        native_codegen,
        tmp_path,
        """
let low: Matrix[byte] = m![0, 1, 254, 255]
let one: byte = 1
print(low + m![255, 254, 1, 0])
print(low - low)
print(low * one)
print(255 - low)
let small: Matrix[byte] = m![[1], [2]]
let row: Matrix[byte] = m![10, 20]
print(small * row)
print(low / 2)
print(matrix.divide(row, row))
print(matrix.multiply(row, row))
let empty = matrix.zeros[byte]([0, 2])
print((empty + 255).shape())
print(matrix.scalar[byte](254) + one)
let total: Matrix[byte] = m![1, 2]
let mutable = total
mutable += 250
print(mutable)
print(matrix.greater(low, 1))
print(matrix.equal(low, 255))
print(matrix.where(matrix.less(low, 2), low, 7))
print(matrix.minimum(low, 254))
print(matrix.maximum(1, low))
print(low.clip(1, 254))
print(low.abs())
""",
        [
            "[255, 255, 255, 255]",
            "[0, 0, 0, 0]",
            "[0, 1, 254, 255]",
            "[255, 254, 1, 0]",
            "[[10, 20],",
            " [20, 40]]",
            "[0, 0.5, 127, 127.5]",
            "Ok([1, 1])",
            _error("Overflow", "matrix.multiply: integer overflow at [1]: 20 * 20 does not fit in byte"),
            "[0, 2]",
            "255",
            "[251, 252]",
            "[false, false, true, true]",
            "[false, false, false, true]",
            "[0, 1, 7, 7]",
            "[0, 1, 254, 254]",
            "[1, 1, 254, 255]",
            "[1, 1, 254, 254]",
            "[0, 1, 254, 255]",
        ],
    )


@pytest.mark.e2e
def test_reductions_order_and_shapes(native_codegen: Path, tmp_path: Path) -> None:
    _check(
        native_codegen,
        tmp_path,
        """
let m: Matrix[byte] = m![[255, 1], [254, 255]]
let total: int64 = m.sum()
print(total)
print(m.prod())
let columns: Matrix[int64] = m.sum(0)
print(columns)
print(m.prod(1))
let running: Matrix[int64] = m.cumsum(0)
print(running)
print(m.cumprod(1))
print(m.min())
print(m.max(0).dtype())
print(m.mean())
print(m.var())
print(m.std(0))
print(m.median())
print(m.quantile(1.0, 0))
print(m.argmin())
print(m.argmax(1))
print(m.sort(1))
print(m.argsort(1))
print(m.unique())
print(m.unique().dtype())
print(m.unique().searchsorted(m))
print(matrix.equal(m, 1).any())
print(m.nonzero().shape())
print(m.transpose())
print(m.reshape([4]).flip(0))
print(m.diagonal())
print(m.repeat(2, 0).shape())
print(matrix.concatenate([m, m], 0).dtype())
print(matrix.stack([m, m], 0).sum())
print(matrix.zeros[byte]([0]).sum())
print(matrix.zeros[byte]([0]).prod())
print(matrix.scalar[byte](255).sum())
""",
        [
            "765",
            "16516350",
            "[[509, 256]]",
            "[[255],",
            " [64770]]",
            "[[255, 1],",
            " [509, 256]]",
            "[[255, 255],",
            " [254, 64770]]",
            "1",
            "byte",
            "191.25",
            "12065.1875",
            "[[0.5, 127]]",
            "254.5",
            "[[255, 255]]",
            "1",
            "[[0],",
            " [1]]",
            "[[1, 255],",
            " [254, 255]]",
            "[[1, 0],",
            " [0, 1]]",
            "[1, 254, 255]",
            "byte",
            "[[2, 0],",
            " [1, 2]]",
            "true",
            "[4, 2]",
            "[[255, 254],",
            " [1, 255]]",
            "[255, 254, 1, 255]",
            "[255, 255]",
            "[4, 2]",
            "byte",
            "1530",
            "0",
            "1",
            "255",
        ],
    )


@pytest.mark.e2e
def test_product_is_int32_up_to_its_limit(native_codegen: Path, tmp_path: Path) -> None:
    _check(
        native_codegen,
        tmp_path,
        """
let a: Matrix[byte] = m![[255, 255]]
let b: Matrix[byte] = m![[255], [255]]
let squared: Matrix[int32] = a.matmul(b)
print(squared)
let checked: Matrix[int32] = try matrix.matmul(a, b)
print(checked.dtype())
let fits = matrix.full[byte]([33025], 255)
print(fits.matmul(fits))
let over = matrix.full[byte]([33026], 255)
match matrix.matmul(over, over):
    Ok(value) => print(value)
    Err(problem) => print(problem.message)
""",
        [
            "[[130050]]",
            "int32",
            "2147450625",
            "matrix.matmul: integer overflow at []: the sum of products does not fit in int32",
        ],
    )


@pytest.mark.e2e
def test_conversions_check_the_range(native_codegen: Path, tmp_path: Path) -> None:
    _check(
        native_codegen,
        tmp_path,
        """
let edges: Matrix[byte] = m![0, 255]
print(edges.convert[int32]())
print(edges.convert[int64]())
print(edges.convert[float32]())
print(edges.convert[float64]())
print(edges.convert[int8]())
let exact: Matrix[int32] = m![0, 255]
print(exact.convert[byte]())
let high: Matrix[int32] = m![256]
print(high.convert[byte]())
let negative: Matrix[int8] = m![-1]
print(negative.convert[byte]())
print(m![0.5].convert[byte]())
print(m![256.0].convert[byte]())
print((m![0.0] / m![0.0]).convert[byte]())
let numbers: list[int64] = [256]
let low: list[int64] = [-1]
let first: Result[Matrix[byte], matrix.MatrixError] = matrix.from_list(numbers)
let second: Result[Matrix[byte], matrix.MatrixError] = matrix.from_list(low)
print(first)
print(second)
""",
        [
            "Ok([0, 255])",
            "Ok([0, 255])",
            "Ok([0, 255])",
            "Ok([0, 255])",
            _error("Conversion", "matrix.convert: the value 255 at [1] has no exact int8"),
            "Ok([0, 255])",
            _error("Conversion", "matrix.convert: the value 256 at [0] has no exact byte"),
            _error("Conversion", "matrix.convert: the value -1 at [0] has no exact byte"),
            _error("Conversion", "matrix.convert: the value 0.5 at [0] has no exact byte"),
            _error("Conversion", "matrix.convert: the value 256 at [0] has no exact byte"),
            _error("Conversion", "matrix.convert: the value nan at [0] has no exact byte"),
            _error("Conversion", "matrix.from_list: the value 256 at [0] has no exact byte"),
            _error("Conversion", "matrix.from_list: the value -1 at [0] has no exact byte"),
        ],
    )


def _table(rows: list[list[int]]) -> str:
    return "[" + ",\n ".join(f"[{', '.join(map(str, row))}]" for row in rows) + "]"


@pytest.mark.e2e
def test_random_elements_match_a_wider_computation(native_codegen: Path, tmp_path: Path) -> None:
    generator = random.Random(59)
    height, width = 7, 5
    a = [[generator.randrange(128, 256) for _ in range(width)] for _ in range(height)]
    b = [[generator.randrange(0, 128) for _ in range(width)] for _ in range(height)]
    row = [generator.randrange(0, 2) for _ in range(width)]
    columns = [list(column) for column in zip(*b, strict=True)]
    results = [
        [[x - y for x, y in zip(left, right, strict=True)] for left, right in zip(a, b, strict=True)],
        [[x * y for x, y in zip(left, row, strict=True)] for left in b],
        [[x + y for x, y in zip(left, right, strict=True)] for left, right in zip(b, b, strict=True)],
        [
            [sum(x * y for x, y in zip(left, column, strict=True)) for column in columns]
            for left in zip(*a, strict=True)
        ],
        [[sum(column) for column in zip(*a, strict=True)]],
        [sorted(line) for line in a],
    ]
    _check(
        native_codegen,
        tmp_path,
        f"""
let a: Matrix[byte] = m![{", ".join(map(str, a))}]
let b: Matrix[byte] = m![{", ".join(map(str, b))}]
let row: Matrix[byte] = m!{row}
print(a - b)
print(b * row)
print(b + b)
print(a.transpose().matmul(b))
print(a.sum(0))
print(a.sort(1))
""",
        "\n".join(map(_table, results)).splitlines(),
    )


@pytest.mark.e2e
def test_statistics_and_linear_algebra_read_bytes(native_codegen: Path, tmp_path: Path) -> None:
    header = """import std.numbers.matrix as matrix
import std.numbers.linalg as linalg
import std.numbers.series as series
import std.numbers.stats as stats

fn main() -> Result[None, Error]:
"""
    _check(
        native_codegen,
        tmp_path,
        """
let m: Matrix[byte] = m![[2, 0], [0, 4]]
print(stats.mean(m))
print(stats.median(m))
print(stats.distances(m, m).get([0, 0]))
print(linalg.determinant(m))
print((try linalg.solve(m, m![2.0, 4.0])))
let line: Matrix[byte] = m![1, 3, 6]
print(series.differences(line))
""",
        ["1.5", "1", "0", "8", "[1, 1]", "[2, 3]"],
        header,
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("operation", "message"),
    [
        ("print(m + 1)", "matrix +: integer overflow at [1]: 255 + 1 does not fit in byte"),
        ("print(m - 1)", "matrix -: integer overflow at [0]: 0 - 1 does not fit in byte"),
        ("print(m * m)", "matrix *: integer overflow at [1]: 255 * 255 does not fit in byte"),
    ],
)
def test_an_overflow_stops_the_program(native_codegen: Path, tmp_path: Path, operation: str, message: str) -> None:
    result = _run(native_codegen, tmp_path, f"let m: Matrix[byte] = m![0, 255]\n{operation}")
    assert result.returncode == 1, result.stderr
    assert message in result.stderr


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("let a: Matrix[byte] = m![256]", "E0380"),
        ("let a: Matrix[byte] = m![-1]", "E0380"),
        ("print(m + 256)", "E0380"),
        ("print(m - -1)", "E0380"),
        ("m.set([0], 256)", "E0380"),
        ("print(matrix.full[byte]([1], 256))", "E0380"),
        ("print(m + wide)", "E0300"),
        ("print(wide + small)", "E0300"),
        ("print(m + signed)", "E0300"),
        ("print(m + int32(1))", "E0300"),
        ("print(m + 0.5)", "E0300"),
        ("print(matrix.add(m, int32(1)))", "E0300"),
        ("print(m.negate())", "E0300"),
        ("print(m.sqrt())", "E0300"),
        ("print(matrix.is_nan(m))", "E0300"),
    ],
)
def test_other_types_and_values_are_rejected(native_codegen: Path, tmp_path: Path, statement: str, code: str) -> None:
    (tmp_path / "main.sl").write_text(
        f"""import std.numbers.matrix as matrix

fn main():
    let m: Matrix[byte] = m![1]
    let wide: Matrix[int32] = m![1]
    let signed: int8 = 1
    let small: byte = 1
    {statement}
""",
        encoding="utf-8",
    )
    built = subprocess.run(
        [native_codegen, "compile-object", tmp_path / "main.sl", tmp_path / "program.o"],
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert built.returncode != 0
    assert code in built.stdout + built.stderr, built.stdout + built.stderr
