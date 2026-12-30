"""Check user-facing diagnostics across both standalone entry points."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.frontend.native_linker import invoke


@pytest.mark.parametrize("args", [("init",), ("script", "foo"), ("unknown", "one", "two")])
def test_unknown_command_lists_public_choices(native_codegen: Path, tmp_path: Path, args: tuple[str, ...]) -> None:
    result = invoke((native_codegen, os.environ.copy()), tmp_path / "unused", *args)
    assert result.returncode == 2 and not result.stdout
    assert f"invalid choice: '{args[0]}'" in result.stderr
    assert all(name in result.stderr for name in ("build", "check", "run", "test"))


def test_missing_record_member_names_the_source_type(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text("record Point:\n    x: int32\nfn main():\n    let point = Point { x: 1 }\n    point.z = 2\n")
    result = invoke((native_codegen, os.environ.copy()), source, "legacy", str(source), "--check", "--format=json")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["message"]) == ("E0308", "Unknown member 'z' on 'Point'")


@pytest.mark.e2e
def test_legacy_checks_source_before_creating_build_directory(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "missing.sl"
    missing = invoke(standalone_linker, source, "legacy", str(source))
    assert missing.returncode == 1 and f"File '{source}' not found." in missing.stderr
    target = tmp_path / "target.sl"
    target.write_text("fn main():\n    print(42)\n")
    source.symlink_to(target)
    linked = invoke(standalone_linker, source, "legacy", str(source))
    assert linked.returncode == 1 and f"refusing to follow symlink '{source}'" in linked.stderr
    assert not (tmp_path / "build").exists()


@pytest.mark.e2e
@pytest.mark.parametrize("command", ["build", "run"])
def test_invalid_build_directory_preserves_existing_file(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, command: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main():\n    print(42)\n")
    directory = tmp_path / "build"
    directory.write_text("existing")
    result = invoke(standalone_linker, source, command, str(source))
    assert result.returncode == 1 and f"build dir '{directory}' is not a directory; pass --build-dir" in result.stderr
    assert directory.read_text() == "existing"
    directory.unlink()
    directory.symlink_to(tmp_path)
    result = invoke(standalone_linker, source, command, str(source))
    assert result.returncode == 1 and "symlinked build dir" in result.stderr
    assert not (tmp_path / "main").exists()


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (["--verify=remove", "--check"], "--verify=remove changes a build; it cannot be combined with --check, --test"),
        (
            ["--verify=remove", "--test", "--run"],
            "--verify=remove changes a build; it cannot be combined with --check, --test",
        ),
        (["--sanitize=address", "--filter=a"], "--sanitize requires --test"),
        (["--seed=1", "--no-capture"], "--filter, --no-capture, and --fail-fast require --test"),
        (["--max-shrinks=2"], "--cases, --seed, and --max-shrinks require --test"),
        (["--emit=exe", "--emit=shared"], "--emit=exe and a library (staticlib, shared) need separate builds"),
    ],
)
def test_legacy_validates_conflicting_options_before_reading_source(
    native_codegen: Path, tmp_path: Path, flags: list[str], message: str
) -> None:
    result = invoke((native_codegen, os.environ.copy()), tmp_path / "unused", "legacy", "missing.sl", *flags)
    assert (result.returncode, result.stdout, result.stderr) == (1, "", f"Error: {message}\n")


@pytest.mark.e2e
def test_legacy_run_accepts_options_after_source_and_forwards_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        "import std.system.env as env\nfn main() -> int32:\n    for arg in env.args():\n        print(arg)\n    return 7\n",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "legacy", str(source), "--optm", "--run", "--", "--", "hello world")
    assert (result.returncode, result.stdout, result.stderr) == (7, "--\nhello world\n", "")
    program = source.parent / "build" / "main"
    published = subprocess.run([program, "persisted"], capture_output=True, text=True, timeout=10, check=False)
    assert (published.returncode, published.stdout, published.stderr) == (7, "persisted\n", "")


@pytest.mark.e2e
def test_run_and_legacy_run_preserve_their_signal_exit_statuses(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main() -> None:
    let maximum: int64 = 9223372036854775807
    print(maximum + 1)
""",
        encoding="utf-8",
    )
    modern = invoke(standalone_linker, source, "run", str(source))
    legacy = invoke(standalone_linker, source, "legacy", str(source), "--run")
    assert modern.returncode == 132
    assert legacy.returncode == 252
    assert modern.stderr == legacy.stderr
    assert "overflow" in legacy.stderr
