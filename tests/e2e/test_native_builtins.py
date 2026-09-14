"""End-to-end native tests for the built-in functions.

Each test compiles a small Sigil program through the full pipeline
(lex -> parse -> analyze -> codegen -> llc -> cc) and executes the
resulting binary, checking its stdout against the expected output.

Skipped when the native toolchain (llc, cc) is unavailable.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP


pytestmark = [pytest.mark.e2e, E2E_SKIP]


ROOT = Path(__file__).parents[2]


def _run_and_capture(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text(source)
    completed = subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--build-dir", str(build_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return completed
    binary = build_dir / "program"
    return subprocess.run([str(binary)], cwd=ROOT, capture_output=True, text=True, check=False)


def test_print_i32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(42)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_print_string(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print('hello')
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "hello\n"


def test_print_bool_true_and_false(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(true)
    print(false)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


def test_print_float64(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(3.14)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "3.14"


def test_len_string(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(len('hello'))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_len_list_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let xs: list[int32] = [1, 2, 3, 4, 5]
    print(len(xs))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_len_map_string_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let m: map[string, int32] = {'a': 1, 'b': 2}
    print(len(m))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_abs_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 0 - 7
    print(abs(x))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_abs_float32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let f: float32 = 2.5
    print(abs(f))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2.5"


def test_min_max_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(min(3, 7))
    print(max(3, 7))
    print(min(7, 3))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n7\n3\n"


def test_min_max_float64(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let a: float64 = 1.5
    let b: float64 = 0.5
    print(min(a, b))
    print(max(a, b))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0.5\n1.5"


def test_print_inside_main_with_function_call(tmp_path: Path) -> None:
    """The analyzer-registered 'print' works for plain expression statements
    in main. (Functions returning None that only call print are not yet
    supported by codegen; an explicit return is required.)"""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let name: string = 'world'
    print(name)
    return
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "world\n"


def test_print_runtime_is_linked(tmp_path: Path) -> None:
    """Smoke: the compiled binary actually contains sigil_print_string.

    This guards against silent regressions where print is wired into the
    IR but the C helper is forgotten in runtime_sources.
    """
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text("fn main() -> None:\n    print('x')\n")
    subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--build-dir", str(build_dir)],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    binary = build_dir / "program"
    symbols = subprocess.run(
        ["nm", str(binary)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    if shutil.which("nm") is None:
        pytest.skip("nm not available")
    assert "sigil_print_string" in symbols.stdout


def test_e2e_requires_toolchain(tmp_path: Path) -> None:
    if shutil.which("llc") is None or shutil.which("cc") is None:
        pytest.skip("native compiler toolchain is required")
