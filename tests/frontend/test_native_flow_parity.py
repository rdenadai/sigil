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
