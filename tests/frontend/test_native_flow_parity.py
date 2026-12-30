"""Cross-check the standalone frontend against the Python diagnostics."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            """fn read(flag: bool) -> None:
    let size = 3
    if flag:
        size++
    else:
        size++
    if false and size++ == 4:
        print(1)
    let values: array[int32, size] = ![1, 2, 3, 4]
fn main() -> None:
    read(true)
""",
            [],
        ),
        (
            """fn fail() -> Result[int32, string]:
    return Err('failed')
fn inspect() -> Result[None, string]:
    let size = 1
    let sink = 0
    try:
        (size, sink) := (size++, try fail())
    catch Err(error):
        let values: array[int32, size] = ![0, 0]
    return Ok(None)
""",
            [],
        ),
        (
            """fn inspect(flag: bool) -> None:
    let size = 1
    if flag:
        size++
    let values: array[int32, size] = ![0, 0]
""",
            [("E0380", "Array length must be a non-negative compile-time integer")],
        ),
        (
            """fn main() -> None:
    let a = [[], 5, ['a']]
    print({'a': [], 'b': [1]})
""",
            [],
        ),
        (
            """fn main() -> None:
    let a = [['a'], [], true, [[]]]
""",
            [("E0373", "Cannot infer the type of 'a' from an empty literal")],
        ),
        (
            """fn f(n: int32) -> None:
    let data = match n:
        0 => ([], [1])
        _ => (['x'], [])
    print(data)
fn main() -> None:
    f(0)
""",
            [],
        ),
        (
            """fn main() -> None:
    let nested = true ? [[]] : [[1]]
    print(nested)
""",
            [],
        ),
        (
            """async fn fetch() -> int32:
    return 1
async fn main() -> None:
    let task = fetch()
    print(`{task}`)
""",
            [("E0300", "string interpolation does not support value type Task[int32]")],
        ),
        (
            """fn main() -> None:
    linear let n = 1
    let stored = [n]
    print(n)
""",
            [("E0395", "`n` was stored in another value above")],
        ),
        (
            """fn f(flag: bool) -> int32:
    linear let n = 1
    return flag ? n : n
fn main() -> None:
    print(f(true))
""",
            [],
        ),
        (
            """fn f(flag: bool) -> int32:
    linear let n = 1
    return flag ? n : 0
fn main() -> None:
    print(f(true))
""",
            [("E0394", "`n` is not finished when `flag` is false")],
        ),
        (
            """fn main() -> None:
    linear let n = 1
    try:
        print(n)
    finally:
        let saved = [n]
""",
            [],
        ),
        (
            """@finishes(tx)
fn done[X](tx: X, n: int32) -> int32:
    return n
fn main() -> None:
    linear let tx = 1
    let few = any(1, 2)
    print(done(tx, few))
""",
            [("E0395", "`tx` would be finished by `done` once for each member of the junction")],
        ),
        (
            """protocol Ender:
    @finishes
    fn end(self) -> None
fn f[E: Ender](e: E) -> None:
    linear let a = e
    a.end()
fn main() -> None:
    print(1)
""",
            [],
        ),
        (
            """class Child:
    @finishes
    pub fn end(self) -> None:
        print(1)
fn f(found: Option[Child]) -> None:
    linear let a = found
    a?.end()
fn main() -> None:
    f(None)
""",
            [],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    print(matrix.less(m![1, 2], m![1, 2, 3]))
""",
            [("E0398", "The shapes [2] and [3] do not fit together")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    print(matrix.where(m![true, false], 1, m![1, 2, 3]))
""",
            [("E0398", "The shapes [2] and [3] do not fit together")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    print(matrix.matmul(m![1, 2], m![[1, 2]]))
""",
            [("E0398", "The shapes [2] and [1, 2] do not fit together")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    print(matrix.isclose(m![1, 2], m![1, 2, 3]))
""",
            [("E0398", "The shapes [2] and [3] do not fit together")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    let i: Matrix[int32] = m![[1, 2], [3, 4]]
    print(i / 0)
""",
            [("E0380", "Division by zero")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    print(m![[1], [2]] * m![1, 2, 3] - m![[1, 2]])
""",
            [("E0398", "The shapes [2, 3] and [1, 2] do not fit together")],
        ),
        (
            """enum S:
    Rect { w: int32 }
    Dot
record Rect:
    w: int32
fn f(v: Union[S, Rect]) -> int32:
    return match v:
        Rect { w } => w
        _ => 0
""",
            [("E0324", "Rect could match more than one member of Union[Rect, S]")],
        ),
        (
            """enum S:
    Rect { w: int32 }
    Dot
class Rect:
    pub w: int32 = 0
fn f(v: Union[S, Rect]) -> int32:
    return match v:
        Rect { w } => w
        _ => 0
""",
            [("E0324", "Rect could match more than one member of Union[Rect, S]")],
        ),
        (
            """enum S:
    Rect { w: int32 }
    Dot
record Rect[T]:
    w: T
fn f(v: Union[S, Rect[string]]) -> int32:
    return match v:
        Rect { w: 1 } => 1
        _ => 0
""",
            [("E0324", "Rect could match more than one member of Union[Rect[string], S]")],
        ),
        (
            """enum S:
    Rect { w: int32 }
    Dot
record Rect:
    w: int32
fn f(v: Union[S, Rect]) -> int32:
    return match v:
        Rect { ..._ } => 1
        _ => 0
""",
            [("E0324", "Rect could match more than one member of Union[Rect, S]")],
        ),
        (
            """enum S:
    Rect { w: int32 }
    Dot
record Dot:
    w: int32
fn f(v: Union[S, Dot]) -> int32:
    return match v:
        Dot { w } => w
        _ => 0
""",
            [("E0324", "Dot could match more than one member of Union[Dot, S]")],
        ),
        (
            """record Point:
    x: int32
fn main() -> int32:
    return match (Point { x: 1 }, 2):
        (Point { x }, y) => x
        _ => 0
""",
            [("E0321", "Match arm is unreachable after an irrefutable pattern")],
        ),
        (
            """record Point:
    x: int32
fn main() -> int32:
    return match (Point { x: 1 }, 2):
        (Point { x } as point, y) => x
        _ => 0
""",
            [("E0321", "Match arm is unreachable after an irrefutable pattern")],
        ),
        (
            """class Point:
    pub x: int32 = 1
fn main() -> None:
    match (Point(), 1):
        (Point { x }, y) => print(x)
        _ => print(0)
""",
            [],
        ),
        (
            """import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn build[T, S](values: list[S]) -> Result[Matrix[T], MatrixError]:
    return matrix.from_list(values)

fn main() -> None:
    print(build[int32, float64]([]))
""",
            [("E0307", "matrix.from_list cannot convert float64 values to int32")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    let a: Matrix[int8] = m![1, 2] * 2 + m![3, 4]
""",
            [],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    let a: Matrix[int8] = matrix.stack([m![1], m![2]], axis=0)
""",
            [],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    let i: Matrix[int32] = m![[1, 2], [3, 4]]
    let a: Matrix[int32] = matrix.concatenate([m![1], i, i + 1], 0)
""",
            [],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    let i: Matrix[int32] = m![[1, 2], [3, 4]]
    let n: int32 = 3
    n += i
""",
            [("E0300", "Cannot assign Matrix[int32] to int32")],
        ),
        (
            """fn twice[T](m: Matrix[T]) -> Matrix[T]:
    return m + m

fn main() -> None:
    print(1)
""",
            [("E0300", "Cannot perform operation '+' between Matrix[T] and Matrix[T]")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    let f = m![1.5, 2.5]
    print(-f)
""",
            [("E0300", "Unary operator requires numeric operand, got Matrix[float64]")],
        ),
        (
            """import std.numbers.matrix as matrix
fn main() -> None:
    let i: Matrix[int32] = m![[1, 2], [3, 4]]
    let f = m![1.5, 2.5]
    print(matrix.concatenate([i, f], 0))
""",
            [("E0373", "Could not infer type parameter 'T'")],
        ),
    ],
)
def test_native_flow_diagnostics(
    native_codegen: Path, tmp_path: Path, source: str, expected: list[tuple[str, str]]
) -> None:
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    assert result.returncode in (0, 1), result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(item["code"], item["message"]) for item in diagnostics] == expected


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            """fn take(x: int8) -> int8:
    return x
fn main() -> None:
    take(all(1.5))
""",
            ("E0307", "Argument 1 expects int8, got all[float32]"),
        ),
        (
            """fn main() -> int32:
    let source = 3
    let (value, _) = (source * 1000000000, source := 1)
    return value
""",
            ("E0380", "Value 3000000000 out of range for int32"),
        ),
        (
            """class Holder:
    fn get(self) -> int32:
        return self.last
    copy: int32 = self.get()
    last: int32 = 10
fn main() -> None:
    print('ok')
""",
            ("E0367", "Field 'copy' calls 'get', which uses 'last', declared after the field"),
        ),
        (
            """record Entry:
    n: int32
fn order[T](values: list[T]) -> None:
    values.sort()
fn main() -> None:
    order([1, 2])
    order([Entry { n: 1 }])
""",
            ("E0300", "list.sort does not support element type Entry"),
        ),
        (
            """fn main() -> None:
    let safe: Callable[string] = caller

fn caller() -> string:
    let alias: Callable[string, string] = ask
    return alias()

fn ask(text: string = input()) -> string:
    return text
""",
            ("E0300", "Cannot assign caller & {Blocking} to callable"),
        ),
        (
            """fn main() -> None:
    let numbers: set[int64] = {1, 2}
    let nested: list[set[float64]] = [numbers]
""",
            ("E0300", "Converting set[int64] to set[float64] can merge different keys"),
        ),
        (
            """fn main() -> None:
    let value: Result[int32, string] = Ok(1)
    value |> assert_matches(_, Ok(_))
""",
            ("E0385", "assert_matches cannot be a pipe stage"),
        ),
        (
            """fn main() -> None:
    fn f(n: int32) -> int32:
        decreases n
        return n < 1 ? 0 : f(n - 1)
    print(f(1))
""",
            ("E0400", "A local function takes no `decreases`"),
        ),
        (
            """record R:
    n: int32 = R { n: 1, v: 5 }.v
    v = 4
""",
            ("E0373", "The type of field 'v' of 'R' is not known yet"),
        ),
        (
            """enum Shape:
    Empty

fn main() -> None:
    let s: Stringable = Shape.Empty
""",
            ("E0305", "A value of type Shape cannot become a value of protocol 'Stringable'"),
        ),
        (
            """from std.data.collections import SortedSet

fn main() -> None:
    SortedSet[char]().starting_with(c'a')
""",
            ("E0300", "'starting_with' needs keys that are a string, got char"),
        ),
        (
            """let counter: Option[int32] = 1
fn update() -> None:
    counter += 'bad'
""",
            ("E0300", "Cannot perform operation '+' between int32 and string"),
        ),
        (
            """protocol State:
    counter: Option[int32]
fn update(state: State) -> None:
    state.counter += 'bad'
""",
            ("E0300", "Cannot perform operation '+' between int32 and string"),
        ),
        (
            """fn update(value: Union[int32, string, bool]) -> None:
    let item = value
    if item is int32:
        item += 1
""",
            ("E0300", "Cannot perform operation '+' between Union[bool, int32, string] and int32"),
        ),
        (
            """from std.data.collections import SortedMap

fn main() -> None:
    SortedMap[int32, int32]().starting_with(1)
""",
            ("E0300", "'starting_with' needs keys that are a string, got int32"),
        ),
    ],
)
def test_binding_and_member_diagnostics(
    native_codegen: Path, tmp_path: Path, source: str, expected: tuple[str, str]
) -> None:
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(item["code"], item["message"]) for item in diagnostics] == [expected]
    text = run_check(native_codegen, tmp_path, "main.sl")
    assert text.returncode == 1
    assert f"error[{expected[0]}]" in text.stderr


@pytest.mark.parametrize(
    ("expression", "known"),
    [
        ("value ?? 1", True),
        ("value ?? (size := 2)", True),
        ("value ?? (other := 3)", True),
        ("value ?? (size := 3)", False),
        ("value ?? (size := n)", False),
        ("value ?? size++", False),
        ("value ?? value ?? 1", True),
        ("value ?? some(other := 3) ?? (size := 2)", True),
        ("value ?? some(size := 2) ?? (size := 2)", True),
        ("value ?? some(size := 3) ?? (size := 2)", False),
        ("value ?? some(size++) ?? (size := 2)", False),
    ],
)
def test_coalesce_retains_only_integer_facts_shared_by_every_exit(
    native_check_binary: Path, tmp_path: Path, expression: str, known: bool
) -> None:
    (tmp_path / "main.sl").write_text(
        f"""fn some(x: int32) -> Option[int32]:
    return x
fn pick(value: Option[int32], n: int32):
    let size = 2
    let other = 1
    let ignored = {expression}
    let xs: array[int32, size] = ![0, 0]
"""
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    expected = [] if known else [("E0380", "Array length must be a non-negative compile-time integer")]
    assert [(item["code"], item["message"]) for item in diagnostics] == expected


def test_coalesce_first_operand_always_updates_integer_facts(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn some(x: int32) -> Option[int32]:
    return x
fn pick():
    let size = 1
    let ignored = some(size := 2) ?? 4
    let xs: array[int32, size] = ![0, 0]
"""
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert json.loads(result.stdout)["diagnostics"] == []
