"""Shared helpers for package manager tests: a private package cache and small git repositories."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

GIT_SKIP = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point `$XDG_CACHE_HOME` at the test folder, so no test reads or writes the user's cache.

    The user's git config and sigil configuration (its default index) are left out too: commit signing, hooks, or
    rewrites there must not change a test.
    """
    folder = tmp_path / "xdg-cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(folder))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return folder / "sigil"


def write_files(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return folder


def git(folder: Path, *arguments: str) -> str:
    command = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *arguments]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def git_package(tmp_path: Path) -> Callable[..., Path]:
    """Create or extend a git repository holding a package; each call commits `files` and adds `tag`."""

    def make(name: str, files: dict[str, str], *, tag: str | None = None, version: str = "0.1.0") -> Path:
        folder = tmp_path / "repos" / name
        if not (folder / ".git").exists():
            folder.mkdir(parents=True)
            git(folder, "init", "--quiet")
        write_files(folder, {"sigil.toml": f'[package]\nname = "{name}"\nversion = "{version}"\n', **files})
        git(folder, "add", "--all")
        git(folder, "commit", "--quiet", "--allow-empty", "-m", tag or "change")
        if tag is not None:
            git(folder, "tag", tag)
        return folder

    return make
