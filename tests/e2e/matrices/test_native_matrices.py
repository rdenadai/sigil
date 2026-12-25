"""Matrices in running programs: access, text, equality, and who owns them.

Coverage program: docs/examples/02-intermediate/24-matrices.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, run_asan_binary, run_program, run_with_asan

pytestmark = E2E_SKIP


def check(tmp_path: Path, body: str, expected: str, before: str = "") -> None:
    source = f"import std.numbers.matrix as matrix\n\n{before}\nfn main() -> None:\n"
    run_with_asan(tmp_path, source + "".join(f"    {line}\n" for line in body.strip().splitlines()), expected)


def test_every_element_type_reads_writes_and_prints(tmp_path: Path) -> None:
    kinds = {
        "int8": ("-128, 127", "3", "[3, 127]"),
        "int32": ("-2147483648, 5", "3", "[3, 5]"),
        "int64": ("9223372036854775807, 5", "3", "[3, 5]"),
        "float32": ("0.1, 5", "2.5", "[2.5, 5]"),
        "float64": ("0.1, 1e300", "0.2", "[0.2, 1e+300]"),
        "bool": ("false, false", "true", "[true, false]"),
    }
    body, expected = [], []
    for kind, (elements, value, text) in kinds.items():
        name = f"v_{kind}"
        body += [
            f"let {name}: Matrix[{kind}] = m![{elements}]",
            f"{name}.set([0], {value})",
            f"print({name})",
            f"print({name}.get([0]) == {name}.copy().get([0]))",
            f"print({name}.dtype())",
            f"print(matrix.ones_like({name}))",
        ]
        expected += [text, "true", kind, "[true, true]" if kind == "bool" else "[1, 1]"]
    check(tmp_path, "\n".join(body), "\n".join(expected) + "\n")


def test_shapes_and_constructors(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let zero = matrix.scalar(2.5)
print(zero)
print(zero.get([]))
zero.set([], 3.5)
print(zero)
print(`{zero.rank()} {zero.size()} {zero.shape()}`)
let empty = matrix.zeros[int32]([2, 0, 3])
print(`{empty.rank()} {empty.size()} {empty.shape()}`)
print(empty)
print(m![])
let cube = matrix.full[int8]([2, 1, 2], 7)
print(cube)
print(cube == matrix.full_like(cube, 7))
print(cube == matrix.full[int8]([2, 2], 7))
let shape = cube.shape()
shape.set(0, 9)
print(cube.shape())
let at: list[int64] = [1, 0, 1]
cube.set(at, 1)
print(cube.get(at))
print(cube.get([1, 0, 0]))
""",
        "2.5\n2.5\n3.5\n0 1 []\n3 0 [2, 0, 3]\n[[],\n []]\n[]\n[[[7, 7]],\n [[7, 7]]]\ntrue\nfalse\n[2, 1, 2]\n1\n7\n",
    )


def test_text_of_a_large_matrix_is_bounded(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
print(matrix.zeros([1000]).shape())
let text = `{matrix.zeros[int8]([1000])}`
print(text.len())
print(matrix.zeros([1001]))
let wide = matrix.zeros[int32]([100, 100])
wide.set([99, 99], 5)
print(wide)
let deep = matrix.zeros[int32]([2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2])
let deep_text = `{deep}`
print(deep_text.len() < 1500)
""",
        "[1000]\n3000\n[0, 0, 0, ..., 0, 0, 0]\n"
        "[[0, 0, 0, ..., 0, 0, 0],\n [0, 0, 0, ..., 0, 0, 0],\n [0, 0, 0, ..., 0, 0, 0],\n ...,\n"
        " [0, 0, 0, ..., 0, 0, 0],\n [0, 0, 0, ..., 0, 0, 0],\n [0, 0, 0, ..., 0, 0, 5]]\ntrue\n",
    )


def test_equality_and_identity(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let a = m![0.0, 1.5]
let b = a
print(a is b)
print(a is a.copy())
print(a == a.copy())
print(a == m![-0.0, 1.5])
print(a != m![[0.0, 1.5]])
print([a] == [a.copy()])
let nan = m![0.0 / zero()]
print(nan == nan)
print(any(a, nan) == b)
""",
        "true\nfalse\ntrue\ntrue\ntrue\ntrue\nfalse\nany(true, false)\n",
        "fn zero() -> float64:\n    return 0.0\n",
    )


OWNERS = """
record Box:
    m: Matrix[int32]

class Grid:
    pub cells: Matrix[int32]

    fn new(cells: Matrix[int32]):
        self.cells = cells

    fn bump(amount: int32) -> None:
        self.cells.set([0], self.cells.get([0]) + amount)

class Named(Grid):
    pub extra: Matrix[float64] = m![0.5]

let shared: Matrix[int32] = m![1, 2]

fn change(m: Matrix[int32]) -> Matrix[int32]:
    m.set([0], 50)
    return m

fn pick(flag: bool) -> Option[Matrix[int32]]:
    if flag:
        return m![1, 2]
    return None

fn either(flag: bool) -> Union[string, Matrix[int32]]:
    return flag ? 'text' : m![3]

fn first[T](items: list[T]) -> T:
    return items.get(0)
"""


def test_places_that_share_a_matrix_see_its_changes(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let a: Matrix[int32] = m![1, 2]
let g = Named(a)
g.bump(4)
print(a)
print(g.cells is a)
print(g.extra)
shared.set([1], 9)
print(shared)
shared := m![7]
print(shared)
print(change(a) is a)
print(a)
let nested = [a, a]
nested.get(0).set([0], 3)
print(nested)
print(first(nested) is a)
let named = {'k': a}
named.get('k', m![0]).set([1], 4)
print(a)
let read = lambda i: int64 -> int32 => a.get([i])
a.set([0], 88)
print(read(0))
m![1, 2]
a.copy()
""",
        "[5, 2]\ntrue\n[0.5]\n[1, 9]\n[7]\ntrue\n[50, 2]\n[[3, 2], [3, 2]]\ntrue\n[3, 4]\n88\n",
        OWNERS,
    )


def test_records_and_tuples_keep_a_frozen_copy(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let a: Matrix[int32] = m![1, 2]
let box = Box { m: a }
let pair: tuple[Matrix[int32], int32] = (a, 1)
a.set([0], 8)
print(box)
print(pair)
print(box == Box { m: m![1, 2] })
let (inner, n) = pair
let thawed = inner.copy()
thawed.set([0], n + 5)
print(thawed)
""",
        "Box { m: [1, 2] }\n([1, 2], 1)\ntrue\n[6, 2]\n",
        OWNERS,
    )


def test_options_unions_and_branches(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
print(pick(true) ?? m![0])
print(pick(false) ?? m![0])
print(pick(true)?.size() ?? 0)
print(either(true))
let value = either(false)
if value is Matrix[int32]:
    print(value.get([0]))
let chosen: Matrix[int32] = value is string ? m![1] : m![2]
print(chosen)
let matched: Matrix[int32] = match chosen.get([0]):
    2 => m![4]
    _ => m![5]
print(matched)
""",
        "[1, 2]\n[0]\n2\ntext\n3\n[2]\n[4]\n",
        OWNERS,
    )


def test_effect_handlers_that_resume_zero_one_and_two_times(tmp_path: Path) -> None:
    source = """
effect Ask:
    fn ask(m: Matrix[int32]) -> Matrix[int32]:
        ...

fn work() -> int32 & {Ask}:
    let here: Matrix[int32] = m![1, 2, 3]
    let got = perform Ask.ask(here)
    here.set([0], here.get([0]) + 1)
    let again: Matrix[int32] = m![got.get([0]), here.get([0])]
    print(again)
    let more = perform Ask.ask(again)
    return more.get([0]) + here.get([0])

fn main() -> None:
    let twice = handle work():
        effect Ask.ask(m):
            let one = resume m![m.get([0]) + 10]
            let two = resume m
            return one + two
    print(twice)
    let zero = handle work():
        effect Ask.ask(m):
            let scaled: Matrix[int32] = m![m.get([0]), 5]
            return scaled.get([1])
    print(zero)
    let stopped = handle work():
        effect Ask.ask(m) => abort m.get([1])
    print(stopped)
"""
    # The first resume of `here` gets [11], and the second one `here` itself, which the program then changes.
    run_with_asan(tmp_path, source, "[11, 2]\n[3, 3]\n58\n5\n2\n")


def test_effect_operations_pass_matrices_inside_other_values(tmp_path: Path) -> None:
    source = """
effect Ask:
    fn maybe(n: int32) -> Option[Matrix[int32]]:
        ...
    fn pair(n: int32) -> tuple[Matrix[int32], int32]:
        ...
    fn checked(n: int32) -> Result[Matrix[int32], string]:
        ...
    fn many(n: int32) -> list[Matrix[int32]]:
        ...

fn work() -> int32 & {Ask}:
    let a = (perform Ask.maybe(1)) ?? m![0]
    let (m, n) = perform Ask.pair(2)
    print(m)
    print(perform Ask.checked(n))
    let items = perform Ask.many(3)
    let sum: int32 = 0
    for item in items:
        sum += item.get([0])
        item.set([0], 0)
    print(items)
    return a.get([0]) + sum

fn main() -> None:
    let out = handle work():
        effect Ask.maybe(n):
            let one = resume m![n]
            return one * 100
        effect Ask.pair(n) => resume (m![n, n], 5)
        effect Ask.checked(n) => resume Ok(m![n])
        effect Ask.many(n):
            let made: list[Matrix[int32]] = [m![n], m![4]]
            return resume made
    print(out)
"""
    run_with_asan(tmp_path, source, "[2, 2]\nOk([5])\n[[0], [0]]\n800\n")


def test_an_argument_that_replaces_the_matrix_does_not_free_it(tmp_path: Path) -> None:
    source = """
let shared: Matrix[int32] = m![1, 2]

fn replace() -> int64:
    shared := m![5, 6]
    return 0

fn number() -> int32:
    shared := m![50, 60]
    return 4

fn main() -> None:
    print(shared.get([replace()]))
    shared.set([0], number())
    print(shared)
"""
    run_with_asan(tmp_path, source, "1\n[50, 60]\n")


def test_generators_and_tasks_keep_their_matrices(tmp_path: Path) -> None:
    source = """
import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn rows(m: Matrix) -> Iterator[Matrix[float64]]:
    for i in 0..m.shape().get(0):
        yield m![m.get([i, 0]), m.get([i, 1])]

fn show(m: Matrix) -> Result[None, PipelineError]:
    for row in rows(m):
        print(row)
        if row.get([0]) == 3.0:
            break
    return Ok(None)

async fn scaled(m: Matrix, by: float64) -> Matrix:
    let out = matrix.zeros_like(m)
    for i in 0..3:
        for j in 0..2:
            out.set([i, j], m.get([i, j]) * by)
    return out

async fn main() -> Result[None, MatrixError]:
    let m = m![[1, 2], [3, 4], [5, 6]]
    let _ = show(m)
    let one = spawn(scaled(m, 2.0))
    let two = spawn(scaled(m, 0.5))
    print(await one)
    print(await two)
    print(try matrix.from_rows[int8]([[1, 2], [3, 400]]))
    return Ok(None)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 1
    assert result.stdout == "[1, 2]\n[3, 4]\n[[2, 4],\n [6, 8],\n [10, 12]]\n[[0.5, 1],\n [1.5, 2],\n [2.5, 3]]\n"
    assert result.stderr == ("matrix error [Conversion]: matrix.from_rows: the value 400 at [1, 1] has no exact int8\n")
    checked = run_asan_binary(asan_binary(tmp_path, tmp_path / "build" / "program.ll"))
    assert (checked.returncode, checked.stdout) == (1, result.stdout)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("m.get([0, 2])", "matrix.get: index 2 out of range for axis 1 with length 2"),
        ("m.get([-1, 0])", "matrix.get: index -1 out of range for axis 0 with length 3"),
        ("m.set([3, 0], 1.0)", "matrix.set: index 3 out of range for axis 0 with length 3"),
        ("m.get([0])", "matrix.get: got 1 index for the shape [3, 2]"),
        ("m.get([])", "matrix.get: got 0 indices for the shape [3, 2]"),
        ("m.set(at, 1.0)", "matrix.set: got 3 indices for the shape [3, 2]"),
        ("matrix.zeros([0, 2]).get([0, 0])", "matrix.get: index 0 out of range for axis 0 with length 0"),
        ("matrix.zeros([-1])", "matrix.zeros: dimension 0 is negative in the shape [-1]"),
        ("matrix.full([4294967296, 4294967296], 1.0)", "matrix.full: too many elements for the shape"),
        ("matrix.ones([0, 4294967296, 4294967296])", "matrix.ones: too many elements for the shape"),
        ("matrix.zeros([1000000000, 100000000])", "matrix.zeros: not enough memory for the shape"),
    ],
)
def test_an_invalid_access_or_shape_stops_the_program(tmp_path: Path, line: str, message: str) -> None:
    source = (
        "import std.numbers.matrix as matrix\n\nfn main() -> None:\n    let m = matrix.zeros([3, 2])\n"
        f"    let at: list[int64] = [0, 0, 0]\n    print('start')\n    {line}\n    print('no')\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "start\n")
    assert result.stderr.startswith(f"Runtime error: {message}")


def test_a_frozen_copy_cannot_be_changed(tmp_path: Path) -> None:
    source = (
        OWNERS
        + "\nfn main() -> None:\n    let box = Box { m: m![1, 2] }\n    let inner = box.m\n    inner.set([0], 3)\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 1 and "matrix" in result.stderr


def test_optimized_program(tmp_path: Path) -> None:
    source = """
import std.numbers.matrix as matrix

fn main() -> None:
    let m = matrix.zeros([40, 50])
    let sum: float64 = 0.0
    for i in 0..40:
        for j in 0..50:
            m.set([i, j], float64(i * j))
    for i in 0..40:
        for j in 0..50:
            sum := sum + m.get([i, j])
    print(sum)
"""
    run_with_asan(tmp_path, source, "955500\n", optimize=True)
