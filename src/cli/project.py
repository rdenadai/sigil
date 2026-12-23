"""Project mode: the `sigil.toml` that holds a target, and the source files under a folder."""

from __future__ import annotations

import os
import re
import stat
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

from src.module_graph import ModuleGraphError
from src.packages.manifest import PROJECT_FILE, parse_manifest
from src.packages.model import Manifest
from src.packages.workspace import workspace_of


@dataclass(frozen=True, slots=True)
class Project:
    """A folder with a `sigil.toml`; `name` is None for a workspace root without a package."""

    root: Path
    name: str | None
    version: str | None
    manifest: Manifest | None = field(default=None, compare=False, repr=False)
    # The workspace that lists this project, whose folder holds the lock file; None outside a workspace.
    workspace: Project | None = field(default=None, compare=False, repr=False)


def find_project(target: Path) -> Project | None:
    """Return the project of the nearest `sigil.toml` at or above `target`, or None outside a project.

    `[package]`, `[dependencies]`, and `[workspace]` are read; other sections are ignored. Like git's
    safe.directory, a manifest that another user owns (say, one planted in a shared /tmp) or that cannot be read is
    skipped, so it can neither take over the module root nor fail every check.
    """
    start = target.absolute()
    directory = start if start.is_dir() else start.parent
    texts = _manifests((directory, *directory.parents))
    nearest = next(texts, None)
    if nearest is None:
        return None
    project = _parse(*nearest)
    assert project.manifest is not None
    if project.manifest.members is not None:
        return project
    # A manifest higher up matters only when it is a workspace; a mistake in any other one is not ours to report.
    above = (_parse(manifest, text) for manifest, text in texts if _is_workspace(text))
    workspaces = (found for found in above if found.manifest is not None and found.manifest.members is not None)
    workspace = workspace_of(project, workspaces)
    return project if workspace is project else replace(project, workspace=workspace)


def _is_workspace(text: str) -> bool:
    try:
        return "workspace" in tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        # A workspace that cannot be read must not leave its members with the wrong lock file.
        return re.search(r"^\s*\[\s*workspace\s*\]", text, re.MULTILINE) is not None


def _manifests(folders: Iterable[Path]) -> Iterator[tuple[Path, str]]:
    """Yield the readable `sigil.toml` files of these folders with their text."""
    for folder in folders:
        manifest = folder / PROJECT_FILE
        try:
            status = manifest.lstat()
        except OSError:
            continue
        if hasattr(os, "getuid") and status.st_uid != os.getuid():
            continue
        if stat.S_ISLNK(status.st_mode):
            raise ModuleGraphError(f"refusing to follow symlink '{manifest}'", str(manifest))
        if not stat.S_ISREG(status.st_mode):
            continue
        try:
            contents = manifest.read_bytes()
        except OSError:
            continue
        try:
            text = contents.decode("utf-8")
        except UnicodeError as error:
            raise ModuleGraphError(f"cannot read project file: {error}", str(manifest)) from None
        yield manifest, text


def _parse(manifest: Path, text: str) -> Project:
    parsed = parse_manifest(text, str(manifest))
    return Project(manifest.parent.resolve(), parsed.name, parsed.version, parsed)


def display_path(path: Path) -> str:
    """Name a source by its path from the working directory, or by its absolute path outside it."""
    try:
        cwd = Path.cwd()
    except FileNotFoundError:
        # The working directory was deleted; only an absolute path still names the file.
        return str(path)
    absolute = cwd / path
    return absolute.relative_to(cwd).as_posix() if absolute.is_relative_to(cwd) else str(absolute)


def source_files(directory: Path) -> list[Path]:
    """Return every `*.sl` file under `directory` in path order, skipping hidden entries and symlinks."""
    found = []
    for path in sorted(directory.rglob("*.sl")):
        relative = path.relative_to(directory)
        if path.is_symlink() or not path.is_file() or any(part.startswith(".") for part in relative.parts):
            continue
        found.append(path)
    return found
