"""Native behaviour of `std.system.env`, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/22d-program-arguments.sl.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, compile_program, run_asan_binary

pytestmark = [pytest.mark.e2e, E2E_SKIP]

BODY = """
    for argument in env.args():
        print(`<{argument}>`)
    print(env.get('SIGIL_SET') ?? 'unset')
    print(env.get('SIGIL_EMPTY') ?? 'unset')
    print(env.get('SIGIL_UNSET') ?? 'unset')
    print(env.get('') ?? 'unset')
    print(env.get('SIGIL_SET=olá') ?? 'unset')
    let found = env.vars()
    let names = found.keys()
    names.sort()
    for name in names:
        if name.starts_with('SIGIL_'):
            print(`{name}={found.get(name, '?')}`)
    return int32(env.args().len())
"""
SYNC = f"import std.system.env as env\n\nfn main() -> int32:{BODY}"
ASYNC = f"import std.system.env as env\nimport std.files.io as io\nimport std.chrono.time as time\n\nasync fn main() -> int32:\n    await time.sleep(time.milliseconds(0)){BODY}"
VARIABLES: dict[str, str | bytes] = {
    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    "SIGIL_SET": "olá mundo",
    "SIGIL_EMPTY": "",
    "SIGIL_BAD": b"a\xffb",
}
VARIABLE_LINES = "olá mundo\n\nunset\nunset\nunset\nSIGIL_BAD=a\ufffdb\nSIGIL_EMPTY=\nSIGIL_SET=olá mundo\n"


def run_both(tmp_path: Path, source: str, arguments: list[str | bytes]) -> str:
    """Run the program with `arguments` in both builds; both must print the same and exit with the argument count."""
    outputs = set()
    for index, binary in enumerate(binaries(tmp_path, source)):
        if index == 0:
            result = subprocess.run(
                [binary, *arguments], env=VARIABLES, capture_output=True, text=True, timeout=30, check=False
            )
        else:
            result = run_asan_binary(binary, *arguments, env=VARIABLES)
        assert result.returncode == len(arguments), result.stderr
        outputs.add(result.stdout)
    [output] = outputs
    return output


@pytest.mark.parametrize("source", [SYNC, ASYNC], ids=["sync", "async"])
@pytest.mark.parametrize(
    ("arguments", "printed"),
    [
        ([], ""),
        (["a b", "", "olá 🌍", "--"], "<a b>\n<>\n<olá 🌍>\n<-->\n"),
        ([b"x\xff\xfey", b"\xc3"], "<x\ufffd\ufffdy>\n<\ufffd>\n"),
    ],
    ids=["none", "spaces-empty-unicode", "not-utf8"],
)
def test_arguments_and_variables(tmp_path: Path, source: str, arguments: list[str | bytes], printed: str) -> None:
    assert run_both(tmp_path, source, arguments) == printed + VARIABLE_LINES


def test_module_initializers_see_the_arguments(tmp_path: Path) -> None:
    (tmp_path / "settings.sl").write_text(
        "module settings\nimport std.system.env as env\n\nexport let FIRST = env.args().pop() ?? 'none'\n"
    )
    source = "from settings import FIRST\n\nfn main() -> int32:\n    print(FIRST)\n    return 1\n"
    assert run_both(tmp_path, source, ["last"]) == "last\n"


def test_sigilc_run_passes_the_arguments_after_the_separator(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text(SYNC)
    result = compile_program(program, tmp_path / "build", "--run", "--", "a b", "", "--run")
    assert result.returncode == 3, result.stderr
    assert result.stdout.startswith("<a b>\n<>\n<--run>\n")
