"""Project mode: `sigil.toml` discovery, the project module root, and source discovery."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import src.main as main_module
from src.cli import project as project_module
from src.cli.project import Project, find_project, source_files
from src.module_graph import ModuleGraphError

MANIFEST = '[package]\nname = "demo"\nversion = "0.1.0"\n\n[dependencies]\njson = "0.5.1"\n'


def make_project(root: Path) -> Path:
    (root / "lib").mkdir(parents=True)
    (root / "app").mkdir()
    (root / "sigil.toml").write_text(MANIFEST)
    (root / "lib/util.sl").write_text("export fn double(value: int32) -> int32:\n    return value * 2\n")
    entry = root / "app/start.sl"
    entry.write_text("from lib.util import double\n\nfn main() -> int32:\n    return double(21)\n")
    return entry


def check(entry: Path, capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    assert main_module.main([str(entry), "--check", "--format=json"]) == 0
    return json.loads(capsys.readouterr().out)["diagnostics"]


def test_nearest_manifest_above_the_target_wins(tmp_path: Path) -> None:
    make_project(tmp_path)
    nested = tmp_path / "app/inner"
    nested.mkdir()
    (nested / "sigil.toml").write_text('[package]\nname = "inner"\n')

    assert find_project(tmp_path / "app/start.sl") == Project(tmp_path.resolve(), "demo", "0.1.0")
    assert find_project(nested) == Project(nested.resolve(), "inner", None)


def test_no_manifest_means_no_project(tmp_path: Path) -> None:
    assert find_project(tmp_path / "main.sl") is None


@pytest.mark.parametrize(
    ("manifest", "message", "location"),
    [
        ("[package\n", "cannot read project file: Expected ']' at the end of a table declaration", (1, 9)),
        ("[package]\nname = \n", "cannot read project file: Invalid value", (2, 8)),
        ("[dependencies]\n", "[package] name must be an identifier", (None, None)),
        ('[package]\nversion = "1"\n  name = "my-app"\n', "[package] name must be an identifier", (3, 3)),
        ('[other]\nname = "x"\n[package]\nname = 3\n', "[package] name must be an identifier", (4, 1)),
        ('[package]\nname = "app"\nversion = 1\n', "[package] version must be a string", (3, 1)),
    ],
)
def test_invalid_manifest_is_an_error(
    tmp_path: Path, manifest: str, message: str, location: tuple[int | None, int | None]
) -> None:
    (tmp_path / "sigil.toml").write_text(manifest)
    with pytest.raises(ModuleGraphError) as error:
        find_project(tmp_path)
    assert error.value.message == message
    assert (error.value.line, error.value.column) == location
    assert error.value.code is None


def test_symlinked_manifest_is_refused(tmp_path: Path) -> None:
    (tmp_path / "real.toml").write_text(MANIFEST)
    (tmp_path / "sigil.toml").symlink_to(tmp_path / "real.toml")
    with pytest.raises(ModuleGraphError, match="refusing to follow symlink"):
        find_project(tmp_path)


def test_source_files_skip_hidden_entries_and_symlinks(tmp_path: Path) -> None:
    for name in ("a.sl", "nested/b.sl", ".hidden/c.sl", "nested/.d.sl", "e.txt", "real/f.sl"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    (tmp_path / "link.sl").symlink_to(tmp_path / "a.sl")
    (tmp_path / "linked").symlink_to(tmp_path / "real")

    assert source_files(tmp_path) == [tmp_path / "a.sl", tmp_path / "nested/b.sl", tmp_path / "real/f.sl"]


def test_project_root_is_the_module_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = make_project(tmp_path)
    assert check(entry, capsys) == []

    (tmp_path / "sigil.toml").unlink()
    diagnostics = check(entry, capsys)
    assert "module 'lib.util' not found" in str(diagnostics[0]["message"])


def test_project_entry_declares_its_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = make_project(tmp_path)
    body = entry.read_text()
    entry.write_text(f"module app.start\n\n{body}")
    assert check(entry, capsys) == []

    entry.write_text(f"module start\n\n{body}")
    diagnostics = check(entry, capsys)
    assert diagnostics[0]["message"] == "module declaration 'start' does not match path 'app.start'"
    assert diagnostics[0]["file"] == "start.sl"


def test_broken_manifest_is_a_check_diagnostic(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = make_project(tmp_path)
    (tmp_path / "sigil.toml").write_text("[package]\n")

    diagnostics = check(entry, capsys)
    assert diagnostics[0]["message"] == "[package] name must be an identifier"
    assert diagnostics[0]["file"] == str(tmp_path / "sigil.toml")


def test_manifest_of_another_user_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_project(tmp_path)
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked/sigil.toml").symlink_to(tmp_path / "sigil.toml")
    other_user = os.getuid() + 1
    monkeypatch.setattr(project_module.os, "getuid", lambda: other_user)

    assert find_project(tmp_path / "app/start.sl") is None
    assert find_project(tmp_path / "linked") is None


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a file the user cannot read")
def test_unreadable_manifest_is_ignored(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = tmp_path / "app/start.sl"
    entry.parent.mkdir()
    entry.write_text("fn main() -> int32:\n    return 0\n")
    manifest = tmp_path / "sigil.toml"
    manifest.write_text(MANIFEST)
    manifest.chmod(0)
    try:
        assert find_project(entry) is None
        assert check(entry, capsys) == []
    finally:
        manifest.chmod(0o644)


def test_check_json_in_a_project_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = make_project(tmp_path)
    before = sorted(tmp_path.rglob("*"))

    assert check(entry, capsys) == []
    assert sorted(tmp_path.rglob("*")) == before
