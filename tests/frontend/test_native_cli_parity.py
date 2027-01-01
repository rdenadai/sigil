"""The native `sigil` command reports problems with a file as the reference does."""

from pathlib import Path
import os
import re
import subprocess
import sys

import pytest

from tests.frontend.native_linker import without_native_options

ROOT = Path(__file__).resolve().parents[2]
BROKEN = "fn main() -> None:\n    let x: int32 = 'a'\n"
TESTS = "test 'a':\n    assert 1 == 1\n"


def outcome(command: list[str | Path], folder: Path, environment: dict[str, str] | None = None) -> tuple[int, str, str]:
    # argparse wraps its help to this width.
    environment = (environment or os.environ) | {"COLUMNS": "80"}
    done = subprocess.run(command, cwd=folder, env=environment, capture_output=True, text=True, timeout=120, check=False)
    return done.returncode, done.stdout, done.stderr


def unquoted_choices(result: tuple) -> tuple:
    """Drop the quotes of the choices of argparse, which differ between patch releases of Python."""
    return tuple(
        re.sub(r"\(choose from [^)]*\)", lambda found: found[0].replace("'", ""), part)
        if isinstance(part, str)
        else part
        for part in result
    )


@pytest.mark.parametrize(
    "arguments",
    [
        ["check", "broken.sl"],
        ["check", "missing.sl"],
        ["check", "script"],
        ["tree"],
        [],
        ["unknown"],
        ["--unknown"],
        ["build"],
        ["add"],
        ["check", "--format"],
        ["run", "--unknown", "broken.sl"],
        ["tree", "a", "b"],
        ["--help"],
        *([command, "--help"] for command in ("check", "fmt", "lint")),
        *([command, "--help"] for command in ("new", "fetch", "add", "remove", "update", "tree", "publish")),
    ],
    ids=" ".join,
)
def test_output_matches_the_reference(native_check_binary: Path, tmp_path: Path, arguments: list[str]) -> None:
    for name, source in {"broken.sl": BROKEN, "script": "print('x')\n", "good_test.sl": TESTS}.items():
        (tmp_path / name).write_text(source, encoding="utf-8")
    reference = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); "]
    reference[2] += "from src.cli.command import main; sys.exit(main(sys.argv[1:]))"
    native = outcome([native_check_binary, *arguments], tmp_path)
    assert unquoted_choices(native) == unquoted_choices(outcome([*reference, *arguments], tmp_path))


@pytest.mark.parametrize(
    "arguments",
    [
        ["build", "broken.sl"],
        ["build", "--help"],
        ["run", "--help"],
        ["test", "--help"],
        ["test", "good_test.sl"],
    ],
    ids=" ".join,
)
def test_the_commands_that_build_match_the_reference(
    standalone_linker: tuple[Path, dict[str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
) -> None:
    # These commands build a program, so the frontend that has no LLVM cannot report what the reference reports.
    native_compiler, environment = standalone_linker
    # The reference cannot use the native frontend for a program with contracts and refinements.
    monkeypatch.delenv("SIGIL_NATIVE_FRONTEND", raising=False)
    monkeypatch.delenv("SIGIL_NATIVE_CODEGEN", raising=False)
    for name, source in {"broken.sl": BROKEN, "script": "print('x')\n", "good_test.sl": TESTS}.items():
        (tmp_path / name).write_text(source, encoding="utf-8")
    reference = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); "]
    reference[2] += "from src.cli.command import main; sys.exit(main(sys.argv[1:]))"
    native = outcome([native_compiler, *arguments], tmp_path, environment)
    code, output, errors = unquoted_choices(native)
    native = (code, without_native_options(output), without_native_options(errors))
    assert native == unquoted_choices(outcome([*reference, *arguments], tmp_path))
