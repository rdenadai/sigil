"""Workspaces: several packages in one repository that share one `sigil.lock`.

The root `sigil.toml` lists the folders of the members. A member stays a project of its own, with its own module
root and dependencies; only the versions are chosen together.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from src.packages.manifest import PROJECT_FILE, read_manifest
from src.packages.model import Manifest, PackageError

if TYPE_CHECKING:
    from src.cli.project import Project


@dataclass(frozen=True, slots=True)
class Member:
    folder: Path
    manifest: Manifest


def workspace_of(project: Project, above: Iterable[Project]) -> Project:
    """Return the workspace that lists `project`, or the project itself when none does.

    `above` gives the workspaces of the parent folders, nearest first. Only the nearest decides: a project in its
    folder that it does not list, such as a copy of someone else's package, stays on its own.
    """
    nearest = next(iter(above), None)
    if nearest is None or nearest.manifest is None:
        return project
    listed = {nearest.root / member for member in nearest.manifest.members or ()}
    return nearest if project.root in listed else project


def workspace_members(root: Path, manifest: Manifest) -> list[Member]:
    """Return the packages of a workspace, or the one of a plain project; each member must be a package."""
    members = [Member(root, manifest)] if manifest.name is not None else []
    names = {member.manifest.name: str(member.folder) for member in members}
    for path in manifest.members or ():

        def fail(message: str, path: str = path) -> PackageError:
            return PackageError(f"workspace member '{path}': {message}", manifest.display, line=manifest.members_line)

        folder = root / path
        if folder.resolve() != folder or not folder.is_dir():
            raise fail("not a folder" if not folder.is_dir() else "a member cannot be reached through a symlink")
        found = read_manifest(
            folder / PROJECT_FILE, os.path.join(os.path.dirname(manifest.display), path, PROJECT_FILE)
        )
        if found.members is not None:
            raise fail("a member cannot be a workspace")
        assert found.name is not None
        if found.name in names:
            raise fail(f"the package '{found.name}' is already in '{names[found.name]}'")
        names[found.name] = path
        members.append(Member(folder, found))
    return members
