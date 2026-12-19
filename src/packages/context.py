"""Where the dependencies of a program come from: its project's `sigil.toml`, or its own script block."""

from __future__ import annotations

import sys
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from src.packages.git import GitFetcher
from src.packages.lock import LOCK_FILE, read_lock, render_lock, write_lock
from src.packages.manifest import SCRIPT_START, parse_manifest, script_block
from src.packages.model import Manifest, PackageError, Resolution
from src.packages.resolve import lock_entries, resolve

if TYPE_CHECKING:
    from src.cli.project import Project


@dataclass(frozen=True, slots=True)
class DependencyContext:
    """A manifest, the folder its relative paths start from, and its lock file."""

    base: Path
    manifest: Manifest
    lock_path: Path

    @property
    def lock_display(self) -> str:
        return self.lock_path.name


def context_for(entry: Path, project: Project | None, source: str | None) -> DependencyContext | None:
    """Return the dependency context of `entry`: its project, else a `# /// sigil` block in `source`, else None."""
    block = script_block(source, entry.name) if source is not None else None
    if project is not None:
        if block is not None:
            raise PackageError(
                f"a file in a project cannot have a '{SCRIPT_START}' block; declare dependencies in sigil.toml",
                entry.name,
                line=block[1] - 1,
            )
        assert project.manifest is not None
        return DependencyContext(project.root, project.manifest, project.root / LOCK_FILE)
    if block is None:
        return None
    text, first_line = block
    manifest = parse_manifest(text, entry.name, script=True, first_line=first_line)
    folder = entry.parent.resolve()
    return DependencyContext(folder, manifest, folder / f"{entry.name}.lock")


def load_packages(entry: Path, project: Project | None, source: str) -> Resolution | None:
    """Resolve the packages of `entry` from the lock file and the cache only: no network, no writes."""
    context = context_for(entry, project, source)
    if context is None or not context.manifest.dependencies:
        return None
    lock = read_lock(context.lock_path, context.lock_display)
    return resolve(context.base, context.manifest, lock)


def sync(context: DependencyContext, *, refresh: Collection[str] | None = ()) -> Resolution:
    """Resolve online, fetch what is missing, and write the lock file when it changes.

    Locked versions are kept unless their name is in `refresh`; None refreshes every package.
    """
    lock = read_lock(context.lock_path, context.lock_display)
    kept = {} if refresh is None else {name: entry for name, entry in lock.items() if name not in refresh}
    resolution = resolve(context.base, context.manifest, kept, GitFetcher(), warn=_warn)
    for package in resolution.packages.values():
        if package.missing is not None:
            _warn(f"'{package.name}': {package.missing}")
    entries = lock_entries(resolution)
    # A program whose only dependencies are unsupported registry ones gets no lock file.
    if (entries or context.lock_path.exists()) and write_lock(context.lock_path, render_lock(entries)):
        print(f"Updated {context.lock_display}", file=sys.stderr)
    return resolution


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)
