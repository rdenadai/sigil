"""Project mode: the `sigil.toml` that holds a target, and the source files under a folder."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from src.module_graph import ModuleGraphError
from src.packages.manifest import PROJECT_FILE, parse_manifest
from src.packages.model import Manifest


@dataclass(frozen=True, slots=True)
class Project:
    root: Path
    name: str
    version: str | None
    manifest: Manifest | None = field(default=None, compare=False, repr=False)


def find_project(target: Path) -> Project | None:
    """Return the project of the nearest `sigil.toml` at or above `target`, or None outside a project.

    `[package]` and `[dependencies]` are read; other sections are ignored. Like git's safe.directory, a
    manifest that another user owns (say, one planted in a shared /tmp) or that cannot be read is skipped, so it
    can neither take over the module root nor fail every check.
    """
    start = target.absolute()
    directory = start if start.is_dir() else start.parent
    for folder in (directory, *directory.parents):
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
        parsed = parse_manifest(text, str(manifest))
        assert parsed.name is not None
        return Project(folder.resolve(), parsed.name, parsed.version, parsed)
    return None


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
