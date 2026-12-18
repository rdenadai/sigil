"""Project mode: the `sigil.toml` that holds a target, and the source files under a folder."""

from __future__ import annotations

import re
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

    Only `[package] name` and `version` are read; other sections are ignored.
    """
    start = target.absolute()
    directory = start if start.is_dir() else start.parent
    for folder in (directory, *directory.parents):
        manifest = folder / PROJECT_FILE
        if manifest.is_symlink():
            raise ModuleGraphError(f"refusing to follow symlink '{manifest}'", str(manifest))
        if not manifest.is_file():
            continue
        try:
            package = tomllib.loads(manifest.read_text(encoding="utf-8")).get("package")
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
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
