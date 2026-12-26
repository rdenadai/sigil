"""The commands end without freeing their memory, and nobody can tell from the outside."""

import subprocess
import sys

import pytest

from tests.e2e.native_harness import ROOT

FULL = "/dev/full"


def _run(code: str, **options) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-c", f"import atexit, sys, tempfile\nfrom src.cli.leave import leave\n{code}"]
    options = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, **options}
    return subprocess.run(command, cwd=ROOT, text=True, check=False, timeout=60, **options)


def test_the_end_flushes_and_runs_the_exit_functions_but_frees_nothing() -> None:
    result = _run("""
class Freed:
    def __del__(self):
        print("freed", flush=True)
freed = Freed()
atexit.register(lambda: print("exit function"))
print("out", end=" ")
print("problem", end="", file=sys.stderr)
leave(3)
""")
    assert (result.returncode, result.stdout, result.stderr) == (3, "out exit function\n", "problem")


def test_a_temporary_folder_is_removed(tmp_path) -> None:
    result = _run(f"folder = tempfile.TemporaryDirectory(dir={str(tmp_path)!r})\nleave(0)")
    assert result.returncode == 0, result.stderr
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform != "linux", reason="requires /dev/full")
@pytest.mark.parametrize("status", [0, 1])
def test_a_failed_flush_ends_as_it_does_in_python(status: int) -> None:
    with open(FULL, "w") as full:
        ours = _run(f"print('out')\nleave({status})", stdout=full)
        python = _run(f"print('out')\nsys.exit({status})", stdout=full)
    assert ours.returncode == python.returncode == 120
    assert ours.stderr == python.stderr and "No space left on device" in ours.stderr


@pytest.mark.parametrize("module", ["src.main", "src.cli"])
def test_the_commands_end_this_way(tmp_path, module: str) -> None:
    program = tmp_path / "wrong.sl"
    program.write_text("print(missing)\n")
    arguments = [str(program), "--check"] if module == "src.main" else ["check", str(program)]
    code = f"""
import os, runpy
end = os._exit
os._exit = lambda status: (os.write(1, b"left "), end(status))
sys.argv = ["sigil", *{arguments!r}]
runpy.run_module({module!r}, run_name="__main__")
"""
    result = _run(code)
    assert (result.returncode, result.stdout) == (1, "left "), result.stderr
    assert "Undefined variable 'missing'" in result.stderr
