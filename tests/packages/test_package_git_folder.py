"""A git dependency on a package in a folder of its repository: `folder = "libs/text"`."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from src.packages.git import tree_checksum
from src.packages.lock import parse_lock
from tests.packages.commands import sigil
from tests.packages.conftest import GIT_SKIP, git, write_files
from tests.packages.test_package_git import app, check, lock, remote

# docs/examples/02-intermediate/21-packages/main.sl: git dependencies, sigil.lock, and the package commands.
pytestmark = GIT_SKIP

USE_TEXT = "import text.shout\n\nfn main() -> None:\n    print(text.shout.shout('hi'))\n"
TEXT = {
    "libs/text/sigil.toml": '[package]\nname = "text"\nversion = "0.1.0"\n',
    "libs/text/shout.sl": "import text.parts.mark\n\n"
    "export fn shout(word: string) -> string:\n    return `{word}{text.parts.mark.mark()}`\n",
    "libs/text/parts/mark.sl": "export fn mark() -> string:\n    return '!'\n",
}


@pytest.fixture
def repository(git_package: Callable[..., Path]) -> Path:
    git_package("all", {**TEXT, "app/main.sl": "print(1)\n"}, tag="v1.0.0")
    return git_package("all", {"libs/text/more.sl": ""}, tag="v1.1.0")


def test_only_the_files_of_the_folder_are_fetched(tmp_path: Path, repository: Path, cache: Path, capsys) -> None:
    folder = app(tmp_path, f'text = {{ git = "file://{repository}", folder = "libs/text" }}\n', USE_TEXT)
    assert sigil(["fetch", str(folder)]) == 0
    assert lock(folder) == {"text": ("1.1.0", f"git+file://{repository}?folder=libs/text")}
    [tree] = list((cache / "src").iterdir())
    files = sorted(path.relative_to(tree).as_posix() for path in tree.rglob("*") if path.is_file())
    assert files == ["more.sl", "parts/mark.sl", "shout.sl", "sigil.toml"]
    entry = parse_lock((folder / "sigil.lock").read_text(), "")["text"]
    assert entry.checksum == tree_checksum(repository / "libs/text")
    assert check(folder / "main.sl", capsys) == []
    assert sigil(["fetch", "--locked", str(folder)]) == 0
    assert sigil(["tree", str(folder)]) == 0
    assert f"text 1.1.0 (git+file://{repository}?folder=libs/text#" in capsys.readouterr().out


def test_a_change_outside_the_folder_keeps_the_checksum(
    tmp_path: Path, repository: Path, git_package: Callable[..., Path]
) -> None:
    folder = app(tmp_path, f'text = {{ git = "file://{repository}", folder = "libs/text" }}\n', USE_TEXT)
    assert sigil(["fetch", str(folder)]) == 0
    before = parse_lock((folder / "sigil.lock").read_text(), "")["text"]
    git_package("all", {"app/main.sl": "print(2)\n"}, tag="v1.2.0")
    assert sigil(["update", "--target", str(folder)]) == 0
    after = parse_lock((folder / "sigil.lock").read_text(), "")["text"]
    assert (before.version, after.version) == ("1.1.0", "1.2.0")
    assert before.commit != after.commit and before.checksum == after.checksum


def test_another_folder_is_not_the_locked_package(tmp_path: Path, repository: Path, git_package, capsys) -> None:
    git_package("all", {"old/sigil.toml": '[package]\nname = "text"\n', "old/shout.sl": ""}, tag="v1.3.0")
    folder = app(tmp_path, f'text = {{ git = "file://{repository}", folder = "libs/text" }}\n', USE_TEXT)
    assert sigil(["fetch", str(folder)]) == 0
    manifest = folder / "sigil.toml"
    manifest.write_text(manifest.read_text().replace("libs/text", "old"))
    capsys.readouterr()
    assert sigil(["fetch", "--locked", str(folder)]) == 1
    assert f"requires * from git+file://{repository}?folder=old" in capsys.readouterr().err
    [diagnostic] = check(folder / "main.sl", capsys)
    assert diagnostic["message"] == "package 'text' has no matching lock entry; run `sigil fetch`"


def test_add_writes_the_folder(tmp_path: Path, repository: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = app(tmp_path, "", "fn main() -> None:\n    print(1)\n")
    monkeypatch.chdir(folder)
    url = f"file://{repository}"
    assert sigil(["add", "text", "--git", url, "--folder", "libs/text", "--tag", "v1.0.0"]) == 0
    line = f'text = {{ git = "{url}", folder = "libs/text", tag = "v1.0.0" }}\n'
    assert line in (folder / "sigil.toml").read_text()
    assert lock(folder) == {"text": ("1.0.0", f"git+{url}?folder=libs/text&tag=v1.0.0")}


def wrap(git_package: Callable[..., Path], dependency: str) -> Path:
    manifest = f'[package]\nname = "wrap"\n\n[dependencies]\ntext = {dependency}\n'
    return git_package("wrap", {"sigil.toml": manifest}, tag="v0.1.0")


@pytest.mark.parametrize(
    ("first", "second", "conflict"),
    [
        ('folder = "libs/text", tag = "v1.0.0"', 'folder = "libs/text", version = "^1.0"', False),
        ('folder = "libs/text", version = "^1.0"', 'folder = "libs/text", version = "<1.1"', False),
        ('folder = "libs/text"', 'folder = "old"', True),
        ('folder = "libs/text"', 'version = "^1.0"', True),
        ('folder = "libs/text", tag = "v1.0.0"', 'version = "^1.0"', True),
    ],
)
def test_two_requirements_name_the_same_folder(
    tmp_path: Path, repository: Path, git_package, monkeypatch, capsys, first: str, second: str, conflict: bool
) -> None:
    url = remote(tmp_path, monkeypatch, "all")
    wrapper = wrap(git_package, f'{{ git = "{url}", {second} }}')
    needs = f'text = {{ git = "{url}", {first} }}\nwrap = {{ git = "file://{wrapper}" }}\n'
    folder = app(tmp_path, needs, USE_TEXT)
    assert sigil(["fetch", str(folder)]) == (1 if conflict else 0)
    if conflict:
        assert "error[E0340]: version conflict for package 'text'" in capsys.readouterr().err
    else:
        assert lock(folder)["text"][0] == "1.0.0"


def refused(tmp_path: Path, repository: Path, cache: Path, capsys, name: str) -> str:
    needs = f'text = {{ git = "file://{repository}", folder = "{name}", rev = "HEAD" }}\n'
    folder = app(tmp_path, needs, USE_TEXT)
    assert sigil(["fetch", str(folder)]) == 1
    assert not (folder / "sigil.lock").exists()
    assert not (cache / "src").exists() or not any((cache / "src").iterdir())
    return capsys.readouterr().err


def commit_links(repository: Path, links: dict[str, str]) -> None:
    for name, target in links.items():
        (repository / name).symlink_to(target)
    git(repository, "add", "--all")
    git(repository, "commit", "--quiet", "-m", "links")


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("libs/none", "the repository has no folder 'libs/none' at commit"),
        ("libs/text/shout.sl", "'libs/text/shout.sl' is a file or a symbolic link in the repository, not a folder"),
        ("inside", "'inside' is a file or a symbolic link"),
        ("outside", "'outside' is a file or a symbolic link"),
        ("outside/etc", "the repository has no folder 'outside/etc' at commit"),
    ],
)
def test_the_folder_must_be_a_folder_of_the_commit(
    tmp_path: Path, repository: Path, cache: Path, capsys, name: str, message: str
) -> None:
    commit_links(repository, {"inside": "libs/text", "outside": "/"})
    error = refused(tmp_path, repository, cache, capsys, name)
    assert "error[E0342]: cannot fetch package 'text'" in error and message in error


@pytest.mark.parametrize("target", ["../../sigil.toml", "/etc/passwd"])
def test_a_link_out_of_the_folder_is_refused(
    tmp_path: Path, repository: Path, cache: Path, capsys, target: str
) -> None:
    commit_links(repository, {"libs/text/link": target})
    error = refused(tmp_path, repository, cache, capsys, "libs/text")
    assert f"its link '{target}' leaves the package" in error


def test_a_folder_without_a_manifest(tmp_path: Path, repository: Path, capsys) -> None:
    folder = app(tmp_path, f'text = {{ git = "file://{repository}", folder = "app" }}\n', USE_TEXT)
    assert sigil(["fetch", str(folder)]) == 1
    assert "package has no manifest '<text>/sigil.toml'" in capsys.readouterr().err


def test_a_program_runs_with_a_package_of_a_folder(tmp_path: Path, repository: Path, capfd) -> None:
    write_files(repository, {"libs/text/shout.sl": "not committed"})
    folder = app(tmp_path, f'text = {{ git = "file://{repository}", folder = "libs/text" }}\n', USE_TEXT)
    assert sigil(["run", str(folder / "main.sl")]) == 0
    assert capfd.readouterr().out == "hi!\n"
