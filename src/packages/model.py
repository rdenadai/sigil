"""The values that the package manager passes around: declared dependencies, manifests, and resolved packages."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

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
    """One `[dependencies]` entry: a path, a git repository, or a version from a registry index.

    `folder` is the folder of the package in its git repository, None for the top.
    `index` is the URL of the registry that the entry names; None for a registry version means the default index.
    """

    name: str
    path: str | None = None
    git: str | None = None
    tag: str | None = None
    rev: str | None = None
    version: VersionRange | None = None
    line: int | None = None
    registry: str | None = None
    index: str | None = None
    folder: str | None = None

    @property
    def from_registry(self) -> bool:
        return self.path is None and self.git is None

    @property
    def git_source(self) -> str:
        """The lock source of this git dependency, without the commit."""
        source = f"git+{self.git}"
        if self.folder is not None:
            source += f"?folder={quote(self.folder)}"
        reference = f"tag={self.tag}" if self.tag is not None else f"rev={self.rev}" if self.rev is not None else None
        return source if reference is None else f"{source}{self.source_separator}{reference}"

    @property
    def source_separator(self) -> str:
        """What comes before the tag or the revision in `git_source`."""
        return "?" if self.folder is None else "&"


@dataclass(frozen=True, slots=True)
class VerifySettings:
    """`[verify]`: whether a build needs every proof, and the solver, with the version that such a build accepts."""

    strict: bool = False
    solver: str | None = None


@dataclass(frozen=True, slots=True)
class Manifest:
    """The dependencies of a project or script; `name` is None for a script and for a workspace without a package.

    `members` holds the folders of a workspace, and is None in every other manifest.
    """

    name: str | None
    version: str | None
    dependencies: tuple[Dependency, ...]
    display: str
    registries: dict[str, str] = field(default_factory=dict)
    members: tuple[str, ...] | None = None
    members_line: int | None = None
    verify: VerifySettings | None = None


@dataclass(frozen=True, slots=True)
class Package:
    """A resolved package. `root` is None when the package is not available; `missing` says why.

    A registry package's `source` names its index and index commit, and `repository` its git URL and commit.
    """

    name: str
    version: str | None
    source: str
    checksum: str | None
    root: Path | None
    dependencies: tuple[str, ...]
    missing: str | None = None
    repository: str | None = None


@dataclass(frozen=True, slots=True)
class Resolution:
    """Every package of a program, one version each, and the dependencies the program itself declares.

    `program` names the package in `packages` that holds the program itself, when it is one.
    """

    dependencies: tuple[str, ...]
    packages: dict[str, Package]
    program: str | None = None
