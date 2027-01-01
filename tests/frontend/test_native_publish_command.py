"""Publishing through the standalone compiler uses local Git fixtures and preserves the index format."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.packages.git import tree_checksum
from src.packages.registry import IndexEntry, render_index
from tests.frontend.test_native_fetch import ROOT, package


pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="publishing requires Git")


def git(folder: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *args],
        cwd=folder,
        text=True,
    ).strip()


def catalog(folder: Path) -> Path:
    folder.mkdir()
    git(folder, "init", "--quiet")
    git(folder, "config", "user.name", "Native fixture")
    git(folder, "config", "user.email", "native@example.test")
    git(folder, "config", "commit.gpgsign", "false")
    git(folder, "commit", "--quiet", "--allow-empty", "-m", "initial index")
    return folder


def release(folder: Path, test: str | None = None, *, registry: str | None = None) -> str:
    package(folder, "example")
    if registry is not None:
        manifest = folder / "sigil.toml"
        manifest.write_text(manifest.read_text() + f'\n[registries]\ncorp = "{registry}"\n')
    (folder / "example.sl").write_text("export const answer = 42\n")
    if test is not None:
        (folder / "example_test.sl").write_text(test)
    git(folder, "init", "--quiet")
    git(folder, "add", "--all")
    git(folder, "commit", "--quiet", "-m", "release")
    git(folder, "tag", "v1.2.3")
    return git(folder, "rev-parse", "HEAD")


def tools_for(binary: Path, tmp_path: Path, *, tests: bool = False) -> dict[str, str]:
    tools = tmp_path / "tools"
    tools.mkdir()
    commands = ["git"]
    env = {**os.environ, "PATH": str(tools), "XDG_CACHE_HOME": str(tmp_path / "cache")}
    if tests:
        archive = Path(os.environ.get("SIGIL_RUNTIME_ARCHIVE", f"{binary.resolve()}.runtime.a")).resolve()
        if not archive.is_file():
            pytest.skip("requires native compiler runtime archive")
        env["SIGIL_RUNTIME_ARCHIVE"] = str(archive)
        commands.extend(["cc", "as", "ld", "ar"])
    for name in commands:
        command = shutil.which(name)
        if command is None:
            pytest.skip(f"the native compiler needs {name}")
        (tools / name).symlink_to(command)
    return env


def test_native_publish_and_yank_match_python_index(native_codegen: Path, tmp_path: Path) -> None:
    repository = tmp_path / "package with spaces"
    commit = release(repository)
    index = catalog(tmp_path / "index")
    python_index = catalog(tmp_path / "python-index")
    url = "https://example.test/fixture.git"
    environment = tools_for(native_codegen, tmp_path)
    filename = index / "example.toml"

    def native(*flags: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [native_codegen, "publish", str(repository), "--index", str(index), *flags],
            env=environment,
            capture_output=True,
            text=True,
            timeout=40,
        )

    published = native("--git", url)
    assert published.returncode == 0, published.stderr
    assert published.stdout == f"Published example 1.2.3 to the index at {index}\nPush it with: git -C {index} push\n"
    expected = render_index("example", [IndexEntry("1.2.3", url, "v1.2.3", commit, tree_checksum(repository))])
    assert filename.read_text() == expected
    assert git(index, "log", "-1", "--format=%s") == "publish example 1.2.3"
    assert git(repository, "status", "--porcelain") == ""
    assert git(index, "status", "--porcelain") == ""

    reference = subprocess.run(
        [sys.executable, "-m", "src.cli", "publish", str(repository), "--index", str(python_index), "--git", url],
        cwd=ROOT,
        env={**os.environ, "XDG_CACHE_HOME": str(tmp_path / "python-cache")},
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert reference.returncode == 0, reference.stderr
    assert (python_index / "example.toml").read_bytes() == filename.read_bytes()

    duplicate = native("--git", url)
    assert duplicate.returncode == 1
    assert "versions are immutable" in duplicate.stderr
    assert filename.read_text() == expected
    assert native("--yank", "1.2.3").returncode == 0
    assert filename.read_text() == expected + "yanked = true\n"
    assert git(index, "log", "-1", "--format=%s") == "yank example 1.2.3"
    assert native("--unyank", "1.2.3").returncode == 0
    assert filename.read_text() == expected

    (repository / "dirty").write_text("uncommitted")
    denied = native("--git", url)
    assert denied.returncode == 1
    assert "working tree is not clean" in denied.stderr
    assert git(index, "log", "-1", "--format=%s") == "unyank example 1.2.3"


@pytest.mark.parametrize("passing", [True, False])
def test_native_publish_runs_package_tests_before_changing_index(
    native_codegen: Path, tmp_path: Path, passing: bool
) -> None:
    repository = tmp_path / "package"
    assertion = "true" if passing else "false"
    release(repository, f"test 'before publish':\n    assert {assertion}\n")
    index = catalog(tmp_path / "index")
    original = git(index, "rev-parse", "HEAD")
    result = subprocess.run(
        [
            native_codegen,
            "publish",
            str(repository),
            "--index",
            str(index),
            "--git",
            "https://example.test/pkg.git",
            "--test",
        ],
        env=tools_for(native_codegen, tmp_path, tests=True),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "before publish" in result.stdout
    assert git(repository, "status", "--porcelain") == ""
    if passing:
        assert result.returncode == 0, result.stderr
        assert "Published example 1.2.3" in result.stdout
        assert (index / "example.toml").exists()
        assert git(index, "rev-parse", "HEAD") != original
    else:
        assert result.returncode == 1, result.stderr
        assert "Published" not in result.stdout
        assert not (index / "example.toml").exists()
        assert git(index, "rev-parse", "HEAD") == original


def test_native_publish_named_registry_updates_its_local_clone(native_codegen: Path, tmp_path: Path) -> None:
    repository = tmp_path / "package"
    remote_index = catalog(tmp_path / "registry")
    release(repository, registry=remote_index.as_uri())
    prior = git(remote_index, "rev-parse", "HEAD")
    environment = {
        **tools_for(native_codegen, tmp_path),
        "GIT_AUTHOR_NAME": "Native fixture",
        "GIT_AUTHOR_EMAIL": "native@example.test",
        "GIT_COMMITTER_NAME": "Native fixture",
        "GIT_COMMITTER_EMAIL": "native@example.test",
    }
    result = subprocess.run(
        [native_codegen, "publish", str(repository), "--index", "corp", "--git", "https://example.test/pkg.git"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert result.returncode == 0, result.stderr
    [clone] = list((tmp_path / "cache" / "sigil" / "index").iterdir())
    assert (clone / "example.toml").exists()
    assert git(clone, "log", "-1", "--format=%s") == "publish example 1.2.3"
    assert git(remote_index, "rev-parse", "HEAD") == prior
    assert not (remote_index / "example.toml").exists()
