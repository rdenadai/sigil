"""Workspaces: docs/examples/02-intermediate/21b-workspace/app/main.sl."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

import src.main as main_module
from src.cli.command import main as sigil
from src.cli.project import find_project
from src.packages.lock import parse_lock
from tests.packages.conftest import GIT_SKIP, write_files

EXAMPLE = Path(__file__).parents[2] / "docs/examples/02-intermediate/21b-workspace"


def package(name: str, dependencies: str = "") -> str:
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n\n[dependencies]\n{dependencies}'


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return write_files(
        tmp_path / "work",
        {
            "sigil.toml": '[workspace]\nmembers = ["app", "libs/text"]\n',
            "app/sigil.toml": package("app", 'text = { path = "../libs/text" }\n'),
            "app/main.sl": "import text.title\n\nfn main() -> None:\n    print(text.title.framed('a'))\n",
            "libs/text/sigil.toml": package("text"),
            "libs/text/title.sl": "export fn framed(title: string) -> string:\n    return `<{title}>`\n",
        },
    )


def errors(entry: Path, capsys: pytest.CaptureFixture[str]) -> list[str]:
    capsys.readouterr()
    assert main_module.main([str(entry), "--check", "--format=json"]) == 0
    return [item["message"] for item in json.loads(capsys.readouterr().out)["diagnostics"]]


@pytest.mark.parametrize("start", [".", "app", "libs/text", "app/main.sl"])
def test_every_member_uses_the_lock_file_of_the_root(workspace: Path, start: str, capsys) -> None:
    assert sigil(["fetch", str(workspace / start)]) == 0
    assert [str(path.relative_to(workspace)) for path in workspace.rglob("sigil.lock")] == ["sigil.lock"]
    entries = parse_lock((workspace / "sigil.lock").read_text(), "sigil.lock")
    assert {name: entry.source for name, entry in entries.items()} == {"text": "path+libs/text"}
    assert errors(workspace / "app/main.sl", capsys) == []


def test_a_member_keeps_its_own_module_root(workspace: Path) -> None:
    project = find_project(workspace / "app/main.sl")
    assert project is not None and project.workspace is not None
    assert (project.root, project.name) == (workspace / "app", "app")
    assert project.workspace.root == workspace


def test_a_package_that_the_workspace_does_not_list_stays_alone(workspace: Path) -> None:
    write_files(workspace / "vendor/other", {"sigil.toml": package("other", 'text = { path = "../../libs/text" }\n')})
    assert sigil(["fetch", str(workspace / "vendor/other")]) == 0
    assert (workspace / "vendor/other/sigil.lock").is_file()
    assert not (workspace / "sigil.lock").exists()


def test_a_member_can_only_import_its_own_dependencies(workspace: Path, capsys) -> None:
    write_files(workspace, {"libs/text/title.sl": "import app.util\n"})
    assert sigil(["fetch", str(workspace)]) == 0
    assert errors(workspace / "libs/text/title.sl", capsys) == ["module 'app.util' not found at 'app/util.sl'"]


def test_the_root_can_be_a_package_too(workspace: Path, capsys) -> None:
    root = package("tool", 'text = { path = "libs/text" }\n') + '\n[workspace]\nmembers = ["app", "libs/text"]\n'
    write_files(workspace, {"sigil.toml": root, "tool.sl": "import text.title\nprint(text.title.framed('t'))\n"})
    capsys.readouterr()
    assert sigil(["tree", str(workspace)]) == 0
    assert capsys.readouterr().out == (
        "tool 0.1.0\n  text 0.1.0 (path+libs/text)\napp 0.1.0\n  text 0.1.0 (path+libs/text)\ntext 0.1.0\n"
    )
    assert errors(workspace / "tool.sl", capsys) == []
    assert sigil(["tree", str(workspace / "app")]) == 0
    assert capsys.readouterr().out == "app 0.1.0\n  text 0.1.0 (path+libs/text)\n"


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        ("[workspace]\n", "[workspace] has exactly the key 'members', a list of folders"),
        ('[workspace]\nmembers = ["app"]\nexclude = []\n', "[workspace] has exactly the key 'members'"),
        ('[workspace]\nmembers = ["../app"]\n', "'../app' must be a plain relative path"),
        ('[workspace]\nmembers = ["/app"]\n', "'/app' must be a plain relative path"),
        ('[workspace]\nmembers = ["libs/*"]\n', "'libs/*' cannot have a pattern"),
        ('[workspace]\nmembers = ["a\\u0000b"]\n', "member 'a\\x00b' has a control character"),
        ('[workspace]\nmembers = ["a\\u001bb"]\n', "member 'a\\x1bb' has a control character"),
        ('[workspace]\nmembers = ["app", "app"]\n', "a member is listed twice"),
        ('[workspace]\nmembers = ["gone"]\n', "workspace member 'gone': not a folder"),
        ('[workspace]\nmembers = ["copy"]\n', "the package 'app' is already in"),
        ('[workspace]\nmembers = ["nested"]\n', "a member cannot be a workspace"),
        ('[workspace]\nmembers = ["link"]\n', "cannot be reached through a symlink"),
        ('[dependencies]\nx = "1"\n[workspace]\nmembers = []\n', "[dependencies] needs a [package]"),
    ],
)
def test_a_bad_workspace_is_an_error(workspace: Path, manifest: str, message: str, capsys) -> None:
    (workspace / "link").symlink_to(workspace / "app")
    if "copy" in manifest:
        manifest = manifest.replace('"copy"', '"app", "copy"')
        write_files(workspace / "copy", {"sigil.toml": package("app")})
    write_files(workspace, {"nested/sigil.toml": "[workspace]\nmembers = []\n", "sigil.toml": manifest})
    assert sigil(["fetch", str(workspace)]) == 1
    error = capsys.readouterr().err
    assert "E0343" in error and message in error


@pytest.mark.parametrize(
    "above",
    [
        "this is not TOML, nor a workspace\n",
        '# my workspace\n[package]\nname = "not a name"\n',
        '[package]\nname = "up"\n[tool]\nworkspace = 1\n[dependencies]\nx = 1\n',
    ],
)
def test_a_mistake_in_an_unrelated_manifest_above_is_not_reported(tmp_path: Path, above: str, capsys) -> None:
    write_files(tmp_path, {"sigil.toml": above, "app/sigil.toml": package("app"), "app/main.sl": "print(1)\n"})
    assert errors(tmp_path / "app/main.sl", capsys) == []


def test_a_workspace_that_cannot_be_read_is_reported(workspace: Path, capsys) -> None:
    write_files(workspace, {"sigil.toml": "[workspace]\nmembers = [\n"})
    assert "cannot read project file" in errors(workspace / "app/main.sl", capsys)[0]


def test_a_lock_file_in_a_member_is_reported(workspace: Path, capsys) -> None:
    write_files(workspace, {"app/sigil.lock": "version = 1\n"})
    assert sigil(["fetch", str(workspace)]) == 0
    assert "app/sigil.lock' is not used; the workspace has one lock file" in capsys.readouterr().err


def test_a_workspace_is_not_a_dependency(workspace: Path, capsys) -> None:
    write_files(workspace.parent / "user", {"sigil.toml": package("user", 'work = { path = "../work" }\n')})
    assert sigil(["fetch", str(workspace.parent / "user")]) == 1
    assert "dependency 'work' is a workspace without a package" in capsys.readouterr().err


def test_add_edits_the_member_and_locks_the_workspace(workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.chdir(workspace / "libs/text")
    write_files(workspace / "vendor/extra", {"sigil.toml": package("extra")})
    assert sigil(["add", "extra", "--path", "../../vendor/extra"]) == 0
    assert 'extra = { path = "../../vendor/extra" }' in (workspace / "libs/text/sigil.toml").read_text()
    assert set(parse_lock((workspace / "sigil.lock").read_text(), "sigil.lock")) == {"extra", "text"}
    monkeypatch.chdir(workspace)
    assert sigil(["add", "extra", "--path", "vendor/extra"]) == 1
    assert "[dependencies] needs a [package]" in capsys.readouterr().err
    assert (workspace / "sigil.toml").read_text() == '[workspace]\nmembers = ["app", "libs/text"]\n'


@GIT_SKIP
def test_members_share_one_version_of_a_package(
    workspace: Path, git_package: Callable[..., Path], capsys: pytest.CaptureFixture[str]
) -> None:
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        repository = git_package("mathx", {"ops.sl": f"# {version}\n"}, tag=f"v{version}", version=version)
    url = f'git = "file://{repository}"'
    manifest = workspace / "libs/text/sigil.toml"
    write_files(workspace, {"app/sigil.toml": package("app", f'mathx = {{ {url}, version = "^1.0" }}\n')})
    manifest.write_text(package("text", f'mathx = {{ {url}, version = "<1.2" }}\n'))
    assert sigil(["fetch", str(workspace / "app")]) == 0
    assert parse_lock((workspace / "sigil.lock").read_text(), "sigil.lock")["mathx"].version == "1.1.0"

    manifest.write_text(package("text", f'mathx = {{ {url}, version = "^2.0" }}\n'))
    assert sigil(["fetch", str(workspace)]) == 1
    assert "libs/text/sigil.toml" in (error := capsys.readouterr().err) and "E0340" in error


def test_the_example_is_locked(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(EXAMPLE, copy, ignore=shutil.ignore_patterns("build"))
    assert sigil(["fetch", str(copy)]) == 0
    assert (copy / "sigil.lock").read_text() == (EXAMPLE / "sigil.lock").read_text()
