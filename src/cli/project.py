"""Project mode: the `sigil.toml` that holds a target, and the source files under a folder."""

from __future__ import annotations

import os
import re
import stat
import tomllib
from dataclasses import dataclass
from pathlib import Path

from src.module_graph import ModuleGraphError

PROJECT_FILE = "sigil.toml"
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True, slots=True)
class Project:
    root: Path
    name: str
    version: str | None


def find_project(target: Path) -> Project | None:
    """Return the project of the nearest `sigil.toml` at or above `target`, or None outside a project.

    Only `[package] name` and `version` are read; other sections are ignored. Like git's safe.directory, a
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
            package = tomllib.loads(contents.decode("utf-8")).get("package")
        except (UnicodeError, tomllib.TOMLDecodeError) as error:
            raise ModuleGraphError(f"cannot read project file: {error}", str(manifest)) from None
        if not isinstance(package, dict):
            package = {}
        name = package.get("name")
        if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name):
            raise ModuleGraphError("[package] name must be an identifier", str(manifest))
        version = package.get("version")
        if version is not None and not isinstance(version, str):
            raise ModuleGraphError("[package] version must be a string", str(manifest))
        return Project(folder.resolve(), name, version)
    return None


def source_files(directory: Path) -> list[Path]:
    """Return every `*.sl` file under `directory` in path order, skipping hidden entries and symlinks."""
    found = []
    for path in sorted(directory.rglob("*.sl")):
        relative = path.relative_to(directory)
        if path.is_symlink() or not path.is_file() or any(part.startswith(".") for part in relative.parts):
            continue
        found.append(path)
    return found
