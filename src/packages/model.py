"""The values that the package manager passes around: declared dependencies, manifests, and resolved packages."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.module_graph import INVALID, ModuleGraphError
from src.packages.version import VersionRange


class PackageError(ModuleGraphError):
    """A problem with a manifest, the lock file, or a dependency; most carry a diagnostic code."""

    def __init__(
        self,
        message: str,
        filename: str,
        *,
        line: int | None = None,
        column: int | None = None,
        code: str | None = INVALID,
    ) -> None:
        super().__init__(message, filename, line=line, code=code)
        self.column = column


@dataclass(frozen=True, slots=True)
class Dependency:
    """One `[dependencies]` entry: a path, a git repository, or (not supported yet) a registry version."""

    name: str
    path: str | None = None
    git: str | None = None
    tag: str | None = None
    rev: str | None = None
    version: VersionRange | None = None
    line: int | None = None

    @property
    def git_source(self) -> str:
        """The lock source of this git dependency, without the commit."""
        query = f"?tag={self.tag}" if self.tag is not None else f"?rev={self.rev}" if self.rev is not None else ""
        return f"git+{self.git}{query}"


@dataclass(frozen=True, slots=True)
class Manifest:
    """The dependencies of a project or script; `name` is None for a script."""

    name: str | None
    version: str | None
    dependencies: tuple[Dependency, ...]
    display: str


@dataclass(frozen=True, slots=True)
class Package:
    """A resolved package. `root` is None when the package is not available; `missing` says why."""

    name: str
    version: str | None
    source: str
    checksum: str | None
    root: Path | None
    dependencies: tuple[str, ...]
    missing: str | None = None


@dataclass(frozen=True, slots=True)
class Resolution:
    """Every package of a program, one version each, and the dependencies the program itself declares."""

    dependencies: tuple[str, ...]
    packages: dict[str, Package]
