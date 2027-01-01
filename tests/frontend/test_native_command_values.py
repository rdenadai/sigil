"""CLI option boundaries. Coverage program: docs/examples/01-basics/02-variables.sl."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tests.frontend.native_linker import without_native_options


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["test", "--format=json", "--filter", "--fail-fast"], "--filter: expected one argument"),
        (["legacy", "--test", "--filter", "--fail-fast"], "--filter: expected one argument"),
        (["test", "--format=json", "--emit=exe"], "--emit=exe"),
        (["build", "--emit=header", "--link-arg", "--verbose"], "--link-arg: expected one argument"),
        (["build", "--emit=header", "--build-dir", "--optimize"], "--build-dir: expected one argument"),
        (["run", "--build-dir", "--optimize"], "--build-dir: expected one argument"),
        (["legacy", "--build-dir", "--check"], "--build-dir: expected one argument"),
        (["run", "--verify"], "--verify"),
        (["run", "--verify=remove"], "--verify"),
        (["legacy", "--check", "--seed=-10"], "--seed: expected a whole number"),
        (["legacy", "--check", "--cases=0"], "--cases: expected a whole number"),
        (["legacy", "--check", "--sanitize=bad"], "--sanitize: invalid choice"),
        (["legacy", "--check", "--format=bad", "--format=json"], "--format: invalid choice"),
        (["test", "--seed=1__0"], "--seed: expected a whole number"),
        (["test", "--seed=18446744073709551616"], "--seed: expected a whole number"),
        (["test", "--cases=+_1"], "--cases: expected a whole number"),
    ],
)
def test_invalid_arguments_stop_before_build_or_test(
    native_codegen: Path, tmp_path: Path, args: list[str], message: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("test 'simple':\n    assert true\n")
    result = subprocess.run([native_codegen, *args, source], cwd=tmp_path, text=True, capture_output=True, timeout=20)
    assert (result.returncode, result.stdout) == (2, "")
    assert message in result.stderr
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize("program", ["fn main():\n    print(1)\n", "fn main():\n    print(x)\n"], ids=["ok", "error"])
def test_check_writes_the_json_of_the_reference(native_codegen: Path, tmp_path: Path, program: str) -> None:
    (tmp_path / "main.sl").write_text(program)
    args = ["check", "--format=json", "main.sl"]
    native = subprocess.run([native_codegen, *args], cwd=tmp_path, text=True, capture_output=True, timeout=20)
    assert native.stdout == reference(tmp_path, args).stdout


def test_a_bad_value_prints_the_usage_of_the_reference(native_codegen: Path, tmp_path: Path) -> None:
    args = ["test", "--seed", "-1", "main.sl"]
    native = subprocess.run([native_codegen, *args], cwd=tmp_path, text=True, capture_output=True, timeout=20)
    expected = reference(tmp_path, args)
    assert (native.returncode, without_native_options(native.stderr)) == (expected.returncode, expected.stderr)


def reference(folder: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = {name: value for name, value in os.environ.items() if not name.startswith("SIGIL_NATIVE_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    return subprocess.run(
        [sys.executable, "-m", "src.cli", *args], cwd=folder, env=env, text=True, capture_output=True, timeout=30
    )


def test_json_capture_conflict_is_a_command_error(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "simple.sl"
    source.write_text("test 'simple':\n    assert true\n")
    result = subprocess.run(
        [native_codegen, "test", "--format=json", "--no-capture", source], text=True, capture_output=True, timeout=20
    )
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == "Error: --no-capture cannot be combined with --format=json\n"


def test_legacy_check_with_run_discards_program_arguments(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text("print(42)\n")
    result = subprocess.run(
        [native_codegen, "legacy", "--check", "--run", "--format=json", source, "--", "--foo"],
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == []
    assert not (tmp_path / "build").exists()


@pytest.mark.e2e
@pytest.mark.parametrize("name", ["main.sl", "-main.sl"])
def test_second_separator_after_source_reaches_program(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, name: str
) -> None:
    compiler, env = standalone_linker
    (tmp_path / name).write_text(
        "import std.system.env as env\nfn main():\n    for arg in env.args():\n        print(arg)\n"
    )
    result = subprocess.run(
        [compiler, "run", "--", name, "--", "--foo"], cwd=tmp_path, env=env, text=True, capture_output=True, timeout=30
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "--\n--foo\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize("command", [["test"], ["legacy", "--test"]])
def test_property_options_accept_signed_and_grouped_numbers(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, command: list[str]
) -> None:
    compiler, env = standalone_linker
    source = tmp_path / "simple.sl"
    source.write_text("test 'simple':\n    assert true\n")
    result = subprocess.run(
        [compiler, *command, "--format=json", "--cases=+1", "--seed=1_000", "--max-shrinks=-0", "--filter", "", source],
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert (result.returncode, result.stderr) == (0, "")
    [case] = json.loads(result.stdout)["results"]
    assert (case["name"], case["status"]) == ("simple", "pass")
