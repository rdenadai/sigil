"""Check the entry, induction, termination and exit obligations separately."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


COUNT = """pure fn count(n: int32) -> int32:
    requires 0 <= n <= 100
    ensures result == n
    let i = 0
    loop i < n:
        invariant 0 <= i <= n
        i += 1
    return i
"""
TOTAL = COUNT.replace("        i += 1", "        decreases n - i\n        i += 1")
BREAK = """pure fn leaves(n: int32) -> int32:
    requires 0 < n < 100
    ensures result == n + 1
    let i = 0
    loop:
        invariant 0 <= i <= n
        i += 1
        if i > n:
            break
    return i
"""


@pytest.mark.parametrize(
    ("program", "condition"),
    [
        (COUNT, " (1 only if they end)"),
        (BREAK, " (1 only if they end)"),
        (COUNT.replace("i += 1", "i += 1\n        continue"), " (1 only if they end)"),
        (TOTAL, ""),
    ],
)
def test_loop_proofs_report_termination(
    native_check_binary: Path, tmp_path: Path, program: str, condition: str
) -> None:
    result = verify(native_check_binary, tmp_path, program)
    assert result.stderr == f"verified 1 function(s){condition}, 0 not proven, 0 not verified\n"


@pytest.mark.parametrize(
    ("program", "message", "iteration"),
    [
        (COUNT.replace("let i = 0", "let i = -1"), "`invariant 0 <= i <= n` holds before the loop", False),
        (COUNT.replace("i += 1", "i += 2"), "`invariant 0 <= i <= n` holds after each iteration", True),
        (TOTAL.replace("i += 1", "i += 0"), "the value of `decreases n - i` gets smaller in each iteration", True),
    ],
)
def test_loop_proofs_reject_invalid_claims(
    native_check_binary: Path, tmp_path: Path, program: str, message: str, iteration: bool
) -> None:
    result = verify(native_check_binary, tmp_path, program)
    assert result.stderr.startswith("verified 0 function(s), 1 not proven, 0 not verified\n")
    assert f"warning[E0425]: cannot prove that {message}" in result.stderr
    assert ("in the loop i = " in result.stderr) == iteration


def verify(compiler: Path, tmp_path: Path, program: str) -> subprocess.CompletedProcess[str]:
    if shutil.which("z3") is None:
        pytest.skip("requires z3")
    source = tmp_path / "loop.sl"
    source.write_text(program, encoding="utf-8")
    result = subprocess.run(
        [compiler, "check", "--verify", source.name],
        cwd=tmp_path,
        env=os.environ.copy(),
        text=True,
        capture_output=True,
        timeout=40,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result
