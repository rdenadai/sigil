"""Exercise named pipe stages through the native compiler."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_pipes_through_local_and_imported_calls(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "maths.sl").write_text(
        """module maths

export fn subtract(a: int32, b: int32) -> int32:
    return a - b
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import maths

fn start() -> int32:
    print('start')
    return 5

fn after() -> int32:
    print('after')
    return 4

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    print(start() |> double |> maths.subtract(b=after()))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "start\nafter\n6\n", "")
