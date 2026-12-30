"""The prototype of SEP-103 gives its reviewed vectors in both build modes.

`tests/benchmarks/distributions/vectors.txt` has the inputs and the expected results. No test writes it.
"""

import platform
import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

PROTOTYPE = Path(__file__).parents[1] / "benchmarks/distributions"
# The vectors depend on the C library of the target that made them.
TARGET = pytest.mark.skipif(
    (platform.system(), platform.machine(), platform.libc_ver()[0]) != ("Linux", "x86_64", "glibc"),
    reason="the vectors are for x86-64 Linux with glibc",
)


@E2E_SKIP
@TARGET
@pytest.mark.parametrize("options", [(), ("--optimize",)], ids=["default", "optimize"])
def test_vectors(tmp_path: Path, options: tuple[str, ...]) -> None:
    expected = (PROTOTYPE / "vectors.txt").read_text()
    result = compile_program(PROTOTYPE / "replay.sl", tmp_path / "build", "--run", *options, input_data=expected)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == expected.splitlines()


@E2E_SKIP
@pytest.mark.parametrize("options", [(), ("--optimize",)], ids=["default", "optimize"])
def test_instrumented_generator(tmp_path: Path, options: tuple[str, ...]) -> None:
    result = compile_program(PROTOTYPE / "parity.sl", tmp_path / "build", "--run", *options)
    assert (result.returncode, result.stdout) == (0, "parity ok\n"), result.stderr


def test_vectors_take_every_branch() -> None:
    sources = "".join(path.read_text() for path in PROTOTYPE.glob("*.sl"))
    marks = set(re.findall(r"mark\('([^']+)'\)", sources))
    paths = re.findall(r" path=(\S+)", (PROTOTYPE / "vectors.txt").read_text())
    assert marks - {tag for path in paths for tag in path.split(",")} == set()
