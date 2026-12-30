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
