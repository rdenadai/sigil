"""Check user-facing diagnostics across both standalone entry points."""

import json
import os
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
