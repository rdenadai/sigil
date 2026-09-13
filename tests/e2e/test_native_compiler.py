from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest


pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        shutil.which("llc") is None or shutil.which("cc") is None,
        reason="native compiler toolchain is required",
    ),
]

ROOT = Path(__file__).parents[2]


def run_program(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text(source)

    return subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--run", "--build-dir", str(build_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_native_compiler_executes_arithmetic_and_conditionals(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn answer(value: int32) -> int32:
    if value == 42:
        return value
    else:
        return 0

fn main() -> int32:
    return answer(42)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_class_dispatch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(initial: int32) -> Counter:
        self.value = initial
        return self

    fn current() -> int32:
        return self.value

fn main() -> int32:
    let counter: Counter = Counter(42)
    return counter.current()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_map_get_and_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[int32, int32] = {1: 10}
    values.set(1, 42)
    return values.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr
