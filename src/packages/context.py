"""Where the dependencies of a program come from: its project's `sigil.toml`, or its own script block."""

from __future__ import annotations

import sys
from collections.abc import Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from src.packages.git import GitFetcher
from src.packages.lock import LOCK_FILE, LockEntry, read_lock, render_lock, write_lock
from src.packages.manifest import SCRIPT_START, parse_manifest, script_block
from src.packages.model import Manifest, Package, PackageError, Resolution
from src.packages.resolve import FETCH_HINT, lock_entries, resolve
from src.packages.workspace import Member, workspace_members

if TYPE_CHECKING:
    from src.cli.project import Project


@dataclass(frozen=True, slots=True)
class DependencyContext:
    """A manifest, the folder its relative paths start from, and its lock file.

    In a workspace, `workspace` is the root project: its folder holds the lock file, which covers every member.
    """

    base: Path
    manifest: Manifest
    lock_path: Path
    workspace: Project | None = None

    def members(self) -> list[Member]:
        """The packages whose dependencies the lock file holds."""
        if self.workspace is None:
            return [Member(self.base, self.manifest)]
        assert self.workspace.manifest is not None
        return workspace_members(self.workspace.root, self.workspace.manifest)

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
        workspace = project if project.manifest.members is not None else project.workspace
        lock_folder = workspace.root if workspace is not None else project.root
        return DependencyContext(project.root, project.manifest, lock_folder / LOCK_FILE, workspace)
    if block is None:
        return None
    text, first_line = block
    manifest = parse_manifest(text, entry.name, script=True, first_line=first_line)
    folder = entry.parent.resolve()
    return DependencyContext(folder, manifest, folder / f"{entry.name}.lock")


def load_packages(entry: Path, project: Project | None, source: str) -> Resolution | None:
    """Resolve the packages of `entry` from the lock file and the cache only: no network, no writes."""
    context = context_for(entry, project, source)
    if context is None:
        return None
    manifest = context.manifest
    lock = read_lock(context.lock_path, context.lock_display) if manifest.dependencies else {}
    resolution = resolve(context.base, manifest, lock)
    if manifest.name is None:
        return resolution
    # The modules of a package import each other by its name, also when one of them is the program.
    own = Package(manifest.name, manifest.version, "", None, context.base, resolution.dependencies)
    return replace(resolution, packages={**resolution.packages, manifest.name: own}, program=manifest.name)


def sync(
    context: DependencyContext,
    *,
    refresh: Collection[str] | None = (),
    verify_lock: bool = False,
    locked_only: bool = False,
) -> Resolution:
    """Resolve online, fetch what is missing, and write the lock file when it changes.

    Locked versions are kept unless their name is in `refresh`; None refreshes every package. `verify_lock` checks
    every locked registry package against its index, even when it is cached. `locked_only` fails instead of changing
    the lock file, and fetches nothing that it does not name.
    """
    lock = read_lock(context.lock_path, context.lock_display)
    kept = {} if refresh is None else {name: entry for name, entry in lock.items() if name not in refresh}
    members = context.members()
    roots = [(member.manifest, member.folder) for member in members]
    folder = context.lock_path.parent
    if locked_only and not context.lock_path.exists() and any(manifest.dependencies for manifest, _ in roots):
        raise PackageError(f"no {context.lock_display}; {FETCH_HINT} and commit it", context.lock_display)
    resolution = resolve(
        folder,
        context.manifest,
        kept,
        GitFetcher(),
        warn=_warn,
        verify_lock=verify_lock,
        locked_only=locked_only,
        members=roots,
    )
    for member in members:
        if member.folder != folder and (member.folder / LOCK_FILE).exists():
            _warn(f"'{member.folder / LOCK_FILE}' is not used; the workspace has one lock file")
    entries = lock_entries(resolution)
    if locked_only:
        if changes := _lock_changes(lock, resolution, entries):
            raise PackageError(
                f"{context.lock_display} does not match the manifest; {FETCH_HINT} and commit it:\n"
                + "\n".join(f"  {change}" for change in changes),
                context.lock_display,
            )
        return resolution
    if (entries or context.lock_path.exists()) and write_lock(context.lock_path, render_lock(entries)):
        print(f"Updated {context.lock_display}", file=sys.stderr)
    return resolution


def _lock_changes(lock: dict[str, LockEntry], resolution: Resolution, entries: list[LockEntry]) -> list[str]:
    """What another lock file would say, one line for each package."""
    changes = [package.missing for package in resolution.packages.values() if package.missing is not None]
    if not changes:  # The dependencies of a missing package are not known, so an entry may be one of them.
        changes = [f"nothing requires '{name}'" for name in sorted(lock.keys() - resolution.packages.keys())]
    for entry in entries:
        old = lock.get(entry.name)
        if old is None:
            changes.append(f"'{entry.name}' is not locked")
        elif old != entry:
            changes.append(f"'{entry.name}' is locked as {old.label}, but it is {entry.label}")
    return changes


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)
