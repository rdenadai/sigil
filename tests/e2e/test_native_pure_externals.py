"""Foreign and native calls retain their own effect contracts."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (
            """extern 'C' fn abs(x: int32) -> int32
pure fn use(x: int32) -> int32:
    unsafe:
        return abs(x)
""",
            "a C function that is not declared with `& {}`",
        ),
        (
            """pure fn use() -> string:
    return input()
""",
            "reads the keyboard",
        ),
        (
            """import std.system.env as env
pure fn use() -> None:
    let _ = env.get('HOME')
""",
            "works outside of the program",
        ),
        (
            """import std.files.io as io
pure async fn use() -> None:
    let _ = await io.read_line()
""",
            "works outside of the program",
        ),
    ],
)
def test_external_operations_break_purity(tmp_path: Path, source: str, reason: str) -> None:
    result = run_program(tmp_path, source + "fn main() -> None:\n    print(1)\n", capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr
    assert reason in result.stderr


def test_explicitly_pure_import(tmp_path: Path) -> None:
    source = """extern 'C' fn abs(x: int32) -> int32 & {}
pure fn magnitude(x: int32) -> int32:
    unsafe:
        return abs(x)
fn main() -> None:
    print(magnitude(-3))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"
