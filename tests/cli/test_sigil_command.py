"""The `sigil` command maps its subcommands onto the `sigilc` pipeline and test runner."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.main as main_module
from src import runtime_sources
from src.cli import main as sigil
from tests.packages.commands import sigil as public_cli

ROOT = Path(__file__).parents[2]


def patch_toolchain(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], dict[str, object]]]:
    calls: list[tuple[list[str], dict[str, object]]] = []

    def fake_run_command(command: list[str], **options: object) -> SimpleNamespace:
        # Each build works in a private folder, whose name is random.
        calls.append(([re.sub(r"/\.build-[^/]+", "", part) for part in command], options))
        if "-o" in command:
            Path(command[command.index("-o") + 1]).write_text("")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(main_module, "run_command", fake_run_command)
    monkeypatch.setattr(runtime_sources, "runtime_inputs", lambda: ["prebuilt.o"])
    return calls


def write_program(path: Path) -> Path:
    path.write_text("#!/usr/bin/env sigil\nfn main() -> None:\n    let x: int32 = 1\n")
    return path


def assert_private_copy(program: str, executable: Path) -> None:
    """A run executes its own link to the binary, in a folder of the build folder that it removes afterwards."""
    path = Path(program)
    assert path.name == executable.name
    assert path.parent.parent == executable.parent
    assert path.parent.name.startswith(".run-")
    assert not path.parent.exists()


def test_killed_program_exits_with_128_plus_the_signal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    patch_toolchain(monkeypatch)
    toolchain = main_module.run_command

    def killed(command: list[str], **options: object) -> SimpleNamespace:
        # Only the program runs without a time limit; it dies of SIGSEGV.
        result = toolchain(command, **options)
        return SimpleNamespace(returncode=-11) if options.get("timeout", 60) is None else result

    monkeypatch.setattr(main_module, "run_command", killed)
    source = write_program(tmp_path / "main.sl")

    assert sigil([str(source)]) == 139


def test_file_shorthand_runs_with_every_later_argument(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "script.sl")
    monkeypatch.chdir(tmp_path)

    assert sigil(["script.sl", "a", "--verbose"]) == 0

    command, options = calls[-1]
    assert_private_copy(command[0], tmp_path / "build" / "script")
    assert command[1:] == ["a", "--verbose"]
    # A script is not stopped after the ten seconds that `sigilc --run` allows.
    assert options["timeout"] is None
    assert source.exists()


def test_existing_file_without_extension_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "tool")
    monkeypatch.chdir(tmp_path)

    assert sigil(["tool", "a"]) == 0

    command, _ = calls[-1]
    assert_private_copy(command[0], tmp_path / "build" / "tool")
    assert command[1:] == ["a"]
    assert source.read_text().startswith("#!/usr/bin/env sigil")


def test_script_without_extension_never_overwrites_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "tool")
    original = source.read_text()

    assert sigil(["build", "--build-dir", str(tmp_path), str(source)]) == 1

    assert "would overwrite the source file" in capsys.readouterr().err
    assert source.read_text() == original


@pytest.mark.parametrize(("script", "other"), [("build", None), ("tool", "build")])
@pytest.mark.parametrize("command", ["run", "build"])
def test_file_in_place_of_the_build_folder_is_reported(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    script: str,
    other: str | None,
    command: str,
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / script)
    if other is not None:
        (tmp_path / other).write_text("")

    assert sigil([command, str(source)]) == 1

    assert f"Error: build dir '{tmp_path / 'build'}' is not a directory; pass --build-dir" in capsys.readouterr().err
    assert source.read_text().startswith("#!/usr/bin/env sigil")


def test_sigilc_still_requires_the_extension(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = write_program(tmp_path / "tool")

    assert main_module.main([str(source), "--check"]) == 1
    assert "Input file must have a .sl extension" in capsys.readouterr().err


def test_run_options_go_before_the_file_and_one_separator_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")
    build = tmp_path / "out"

    assert sigil(["run", "--optimize", "--build-dir", str(build), str(source), "--", "--", "-x"]) == 0

    assert calls[0][0][0] == "opt"
    assert_private_copy(calls[-1][0][0], build / "main")
    assert calls[-1][0][1:] == ["--", "-x"]


def test_build_compiles_without_running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    assert sigil(["build", str(source), "--build-dir", str(tmp_path / "build")]) == 0

    assert [command[0] for command, _ in calls] == ["llc", main_module.c_compiler()]


def test_check_json_writes_the_diagnostics_envelope(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("fn main():\n    let x: int32 = 'text'\n")

    assert public_cli(["check", "--format=json", str(source)]) == 0

    envelope = json.loads(capsys.readouterr().out)
    assert envelope["schema"] == "sigilc.diagnostics/1"
    assert envelope["diagnostics"]
    assert not (tmp_path / "build").exists()


def test_check_text_exits_one_on_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("fn main():\n    let x: int32 = 'text'\n")

    assert public_cli(["check", str(source)]) == 1
    assert "bad.sl" in capsys.readouterr().err


def test_test_uses_the_runner(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    program = tmp_path / "bad_test.sl"
    program.write_text("test 'same':\n    assert true\n\ntest 'same':\n    assert true\n")

    assert public_cli(["test", str(program), "--build-dir", str(tmp_path / "build")]) == 1
    assert "Duplicate test name 'same'" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["init", "script"])
def test_unknown_subcommand_is_an_error(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        sigil([command])
    assert stopped.value.code == 2
    error = capsys.readouterr().err
    # Python 3.13 patch releases differ on quoting the choices, so check the parts.
    assert f"invalid choice: '{command}'" in error
    assert all(choice in error for choice in ("run", "build", "check", "test"))


def test_sigilc_run_keeps_its_time_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    assert main_module.main([str(source), "--build-dir", str(tmp_path / "build"), "--run"]) == 0

    assert calls[-1] == ([str(tmp_path / "build" / "main")], {"timeout": 10, "check": False, "capture_output": False})


@pytest.mark.parametrize(("script", "module"), [("sigil", "src.cli"), ("sigilc", "src.main")])
def test_uninstalled_checkout_uses_the_reference(tmp_path: Path, script: str, module: str) -> None:
    checkout = tmp_path / "checkout"
    (checkout / "bin").mkdir(parents=True)
    shutil.copy2(ROOT / "bin" / script, checkout / "bin" / script)
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake_uv = fake_bin / "uv"
    fake_uv.write_text('#!/bin/sh\npwd\nprintf "%s\\n" "$@"\n')
    fake_uv.chmod(0o755)
    environment = {**os.environ, "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}"}

    environment.pop("SIGIL_TOOLCHAIN", None)
    result = subprocess.run(
        [str(checkout / "bin" / script), "x.sl", "--run"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )

    assert result.stdout.splitlines() == [
        str(tmp_path),
        "run",
        "--project",
        str(checkout),
        "python",
        "-P",
        "-m",
        module,
        "x.sl",
        "--run",
    ]


@pytest.mark.parametrize(("script", "usage"), [("sigil", "usage: sigil "), ("sigilc", "usage: sigilc ")])
def test_bin_wrapper_ignores_a_src_package_in_the_working_directory(tmp_path: Path, script: str, usage: str) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src/__init__.py").write_text("")
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake_uv = fake_bin / "uv"
    # Like `uv run --project <root>` with the project installed: <root> is on the path, after the script folder.
    fake_uv.write_text('#!/bin/sh\nshift 2\nexport PYTHONPATH="$1"\nshift\nexec "$@"\n')
    fake_uv.chmod(0o755)
    environment = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
    }

    environment.pop("SIGIL_TOOLCHAIN", None)
    result = subprocess.run(
        [str(ROOT / "bin" / script), "--help"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(usage)


@pytest.mark.parametrize("script", ["sigil", "sigilc"])
def test_bin_wrapper_keeps_the_working_directory(tmp_path: Path, script: str) -> None:
    checkout = tmp_path / "sigil checkout"
    installed = checkout / "build/installed"
    installed.mkdir(parents=True)
    launcher = checkout / "bin" / script
    launcher.parent.mkdir()
    shutil.copy2(ROOT / "bin" / script, launcher)
    caller = tmp_path / "caller"
    (caller / "src").mkdir(parents=True)
    (caller / "src/__init__.py").write_text("raise AssertionError()")
    alias = tmp_path / script
    alias.symlink_to(launcher)
    env = os.environ.copy()
    env.pop("SIGIL_TOOLCHAIN", None)
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("bash", "dirname", "realpath"):
        path = shutil.which(name)
        assert path is not None
        (tools / name).symlink_to(path)
    env["PATH"] = str(tools)

    missing = subprocess.run([alias, "--help"], cwd=caller, env=env, capture_output=True, text=True, timeout=10)
    assert missing.returncode == 2
    assert "build/installed" in missing.stderr
    assert missing.stdout == ""

    installed.rmdir()
    installed.symlink_to(tmp_path / "missing")
    broken = subprocess.run([alias], cwd=caller, env=env, capture_output=True, text=True, timeout=10)
    assert broken.returncode == 2
    assert "build/installed" in broken.stderr
    installed.unlink()
    installed.mkdir()
    executable = installed / script
    executable.write_text('#!/bin/sh\npwd\nprintf "%s\\n" "$@"\nexit 17\n')
    executable.chmod(0o755)
    result = subprocess.run(
        [alias, "a b.sl", "--", "x y"], cwd=caller, env=env, capture_output=True, text=True, timeout=10
    )
    assert result.returncode == 17
    assert result.stdout.splitlines() == [str(caller), "a b.sl", "--", "x y"]
    assert result.stderr == ""


def test_new_creates_a_project_that_checks_and_is_formatted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "hello_app"
    assert public_cli(["new", str(folder)]) == 0
    assert sorted(path.name for path in folder.iterdir()) == [".gitignore", "main.sl", "sigil.toml"]
    assert (folder / "sigil.toml").read_text() == '[package]\nname = "hello_app"\nversion = "0.1.0"\n'
    assert public_cli(["check", str(folder / "main.sl")]) == 0
    assert public_cli(["fmt", "--check", str(folder)]) == 0
    capsys.readouterr()
    assert public_cli(["new", str(folder)]) == 1
    assert "already exists" in capsys.readouterr().err
    assert public_cli(["new", str(tmp_path / "my-app")]) == 1
    assert "is not a package name" in capsys.readouterr().err
    assert not (tmp_path / "my-app").exists()


@pytest.mark.parametrize("script", ["sigil", "sigilc"])
def test_checkout_uses_selected_native_installation(tmp_path: Path, script: str) -> None:
    install = tmp_path / "native install"
    install.mkdir()
    executable = install / script
    executable.write_text('#!/bin/sh\npwd\nprintf "%s\\n" "$@"\nexit 17\n')
    executable.chmod(0o755)
    env = {**os.environ, "SIGIL_TOOLCHAIN": str(install)}
    result = subprocess.run(
        [ROOT / "bin" / script, "a b.sl", "--", "x y"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 17
    assert result.stdout.splitlines() == [str(tmp_path), "a b.sl", "--", "x y"]
    assert result.stderr == ""


@pytest.mark.parametrize("script", ["sigil", "sigilc"])
@pytest.mark.parametrize("selection", ["missing", "relative", "recursive", "empty"])
def test_invalid_native_installation_never_falls_back_to_python(tmp_path: Path, script: str, selection: str) -> None:
    toolchain = {"missing": str(tmp_path), "relative": "bin", "recursive": str(ROOT / "bin"), "empty": ""}[selection]
    result = subprocess.run(
        [ROOT / "bin" / script, "--help"],
        cwd=tmp_path,
        env={**os.environ, "SIGIL_TOOLCHAIN": toolchain},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "SIGIL_TOOLCHAIN" in result.stderr
