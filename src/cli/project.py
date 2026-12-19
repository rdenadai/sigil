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
_TOML_POSITION = re.compile(r" \((?:at line (?P<line>\d+), column (?P<column>\d+)|at end of document)\)$")
# `[package]`, `[ package ]`, or `[package] # comment`; the group is the table name.
_TABLE_HEADER = re.compile(r"\[\s*([^\[\]]*?)\s*\]\s*(?:#.*)?$")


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
            text = contents.decode("utf-8")
            package = tomllib.loads(text).get("package")
        except UnicodeError as error:
            raise ModuleGraphError(f"cannot read project file: {error}", str(manifest)) from None
        except tomllib.TOMLDecodeError as error:
            message, line, column = _toml_error(str(error), text)
            raise _located(f"cannot read project file: {message}", manifest, line, column) from None
        if not isinstance(package, dict):
            package = {}
        name = package.get("name")
        if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name):
            raise _located("[package] name must be an identifier", manifest, *_package_key(text, "name"))
        version = package.get("version")
        if version is not None and not isinstance(version, str):
            raise _located("[package] version must be a string", manifest, *_package_key(text, "version"))
        return Project(folder.resolve(), name, version)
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


def _located(message: str, manifest: Path, line: int | None, column: int | None) -> ModuleGraphError:
    error = ModuleGraphError(message, str(manifest))
    error.line, error.column = line, column
    return error


def _toml_error(error: str, text: str) -> tuple[str, int | None, int | None]:
    """Split a tomllib message from its position; Python 3.13 reports it only inside the message."""
    found = _TOML_POSITION.search(error)
    if found is None:
        return error, None, None
    if found["line"] is None:
        # The end of the document, counted the way tomllib counts positions.
        return error[: found.start()], text.count("\n") + 1, len(text) - text.rfind("\n")
    return error[: found.start()], int(found["line"]), int(found["column"])


def _package_key(text: str, key: str) -> tuple[int | None, int | None]:
    """Return where `key = ...` is written under `[package]`, or no location when it is absent or written inline."""
    section = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("["):
            header = _TABLE_HEADER.match(stripped)
            section = header.group(1) if header else None
        elif section == "package" and re.match(rf"{key}\s*=", stripped):
            return number, line.index(key) + 1
    return None, None


def source_files(directory: Path) -> list[Path]:
    """Return every `*.sl` file under `directory` in path order, skipping hidden entries and symlinks."""
    found = []
    for path in sorted(directory.rglob("*.sl")):
        relative = path.relative_to(directory)
        if path.is_symlink() or not path.is_file() or any(part.startswith(".") for part in relative.parts):
            continue
        found.append(path)
    return found
