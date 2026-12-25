"""Resolve the dependencies of a project or script to one version of each package.

Offline resolution (`fetcher` None) reads only manifests, the lock file, and the cache: `--check` and the
compile step use it, and a package that is not there yet is reported when a module imports it. Online
resolution prefers the locked versions, fetches what is missing, and gives the entries of a new lock file.
"""

from __future__ import annotations

import os
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.packages.git import OLD_CHECKSUM_PREFIX, GitError, GitFetcher, cached_tree, tree_checksum
from src.packages.lock import LockEntry
from src.packages.manifest import PROJECT_FILE, read_manifest
from src.module_graph import CONFLICT, INVALID, NOT_FETCHED
from src.packages.model import Dependency, Manifest, Package, PackageError, Resolution
from src.packages.registry import NO_INDEX, IndexEntry, config_path, default_index, index_file_name, parse_index
from src.packages.version import Version, format_version, parse_version, tag_version

FETCH_HINT = "run `sigil fetch`"
MAX_RESTARTS = 32


@dataclass(frozen=True, slots=True)
class _Origin:
    """Who declares a dependency: its manifest, the folder of its relative paths (None in a fetched package), and
    for a package from a registry, that registry's index, which its bare versions resolve through."""

    display: str
    folder: Path | None
    index: str | None = None


class _Restart(Exception):
    def __init__(self, name: str, version: Version) -> None:
        self.name = name
        self.version = version


def resolve(
    base: Path,
    manifest: Manifest,
    lock: dict[str, LockEntry],
    fetcher: GitFetcher | None = None,
    warn: Callable[[str], None] = lambda message: None,
    *,
    verify_lock: bool = False,
    locked_only: bool = False,
    members: Sequence[tuple[Manifest, Path]] = (),
) -> Resolution:
    """Resolve `manifest`, whose relative paths and lock file belong to the folder `base`.

    For a workspace, `members` replaces it with the manifests that share the lock file, each with its folder. With `verify_lock`, every locked registry package is checked against its index, even when it is cached. With `locked_only`, nothing that the lock does not name is fetched: such a package says in `missing` how the lock differs.
    """
    pins: dict[str, Version] = {}
    warned: set[str] = set()

    def warn_once(message: str) -> None:
        if message not in warned:  # A restart meets the same packages again.
            warned.add(message)
            warn(message)

    for _ in range(MAX_RESTARTS):
        try:
            resolver = _Resolver(base, lock, fetcher, pins, warn_once, verify_lock, locked_only)
            return resolver.run(members or [(manifest, base)])
        except _Restart as restart:
            pins[restart.name] = restart.version
    raise PackageError("dependency resolution did not settle", manifest.display, code=CONFLICT)


def lock_entries(resolution: Resolution) -> list[LockEntry]:
    """The lock file of a resolution; a package that is not available has no entry."""
    return [
        LockEntry(package.name, package.version, package.source, package.checksum, package.repository)
        for package in resolution.packages.values()
        if package.missing is None
    ]


class _Resolver:
    def __init__(
        self,
        base: Path,
        lock: dict[str, LockEntry],
        fetcher: GitFetcher | None,
        pins: dict[str, Version],
        warn: Callable[[str], None],
        verify_lock: bool = False,
        locked_only: bool = False,
    ) -> None:
        self.base = base
        self.verify_lock = verify_lock
        self.locked_only = locked_only
        self.lock = lock
        self.fetcher = fetcher
        self.pins = pins
        self.warn = warn
        self.packages: dict[str, Package] = {}
        self.ranges: dict[str, list[Dependency]] = {}
        self.indexes: dict[str, list[IndexEntry]] = {}
        self._default_index: tuple[str | None] | None = None

    def run(self, roots: Sequence[tuple[Manifest, Path]]) -> Resolution:
        own = {manifest.name: folder for manifest, folder in roots if manifest.name is not None}
        queue = deque(
            (dependency, _Origin(manifest.display, folder))
            for manifest, folder in roots
            for dependency in manifest.dependencies
        )
        while queue:
            dependency, origin = queue.popleft()
            url = dependency.git or dependency.index
            if origin.folder is None and url is not None and is_local_url(url):
                # A fetched package names nothing on the machine that fetched it, as with path dependencies.
                raise self._fail(
                    f"a fetched package cannot have the local {'git' if dependency.git else 'registry'} "
                    f"dependency '{dependency.name}'",
                    dependency,
                    origin,
                    INVALID,
                )
            if dependency.path is None and dependency.tag is None and dependency.rev is None:
                self.ranges.setdefault(dependency.name, []).append(dependency)
            existing = self.packages.get(dependency.name)
            if existing is not None:
                self._check_same(dependency, origin, existing)
                continue
            package, package_manifest, package_origin = self._select(dependency, origin)
            if dependency.name in own and package.root != own[dependency.name]:
                # An import of this name would find the program's own folder and not the package that was asked for.
                raise self._fail(
                    f"version conflict for package '{dependency.name}': this requires {package.source.partition('#')[0]}, "
                    f"but the package at '{own[dependency.name]}' has that name",
                    dependency,
                    origin,
                    CONFLICT,
                )
            self.packages[dependency.name] = package
            if package_manifest is not None and package_origin is not None:
                queue.extend((nested, package_origin) for nested in package_manifest.dependencies)
        dependencies = dict.fromkeys(dependency.name for manifest, _ in roots for dependency in manifest.dependencies)
        return Resolution(tuple(dependencies), dict(sorted(self.packages.items())))

    def _fail(self, message: str, dependency: Dependency, origin: _Origin, code: str) -> PackageError:
        return PackageError(message, origin.display, line=dependency.line, code=code)

    def _select(self, dependency: Dependency, origin: _Origin) -> tuple[Package, Manifest | None, _Origin | None]:
        if dependency.path is not None:
            return self._select_path(dependency, origin)
        if dependency.git is not None:
            return self._select_git(dependency, origin)
        return self._select_registry(dependency, origin)

    def _path_source(self, dependency: Dependency, origin: _Origin) -> tuple[str, Path]:
        assert dependency.path is not None
        if origin.folder is None:
            raise self._fail(
                f"a git package cannot have the path dependency '{dependency.name}'",
                dependency,
                origin,
                INVALID,
            )
        lexical = Path(os.path.normpath(origin.folder / dependency.path))
        real = lexical.resolve()
        relative = Path(os.path.relpath(real, self.base)).as_posix()
        if real != lexical:
            self.warn(f"path dependency '{dependency.name}' follows a symlink to '{relative}'")
        return f"path+{relative}", real

    def _select_path(self, dependency: Dependency, origin: _Origin) -> tuple[Package, Manifest, _Origin]:
        source, folder = self._path_source(dependency, origin)
        display = os.path.relpath(folder / PROJECT_FILE, self.base)
        if not folder.is_dir():
            raise self._fail(
                f"path dependency '{dependency.name}' not found at '{source[5:]}'", dependency, origin, INVALID
            )
        manifest = self._package_manifest(folder, display, dependency, origin)
        package = Package(dependency.name, manifest.version, source, None, folder, _names(manifest))
        return package, manifest, _Origin(display, folder)

    def _package_manifest(self, folder: Path, display: str, dependency: Dependency, origin: _Origin) -> Manifest:
        manifest = read_manifest(folder / PROJECT_FILE, display)
        if manifest.name is None:
            raise self._fail(
                f"dependency '{dependency.name}' is a workspace without a package; name the folder of a member",
                dependency,
                origin,
                INVALID,
            )
        if manifest.name != dependency.name:
            raise self._fail(
                f"dependency '{dependency.name}' names the package '{manifest.name}'; the key must match",
                dependency,
                origin,
                INVALID,
            )
        return manifest

    def _select_git(self, dependency: Dependency, origin: _Origin) -> tuple[Package, Manifest | None, _Origin | None]:
        locked = self._locked(dependency, dependency.git_source)
        version: Version | None
        if locked is not None:
            commit, checksum = locked.commit, locked.checksum
            version = parse_version(locked.version) if locked.version else None
            assert commit is not None and checksum is not None
            folder = cached_tree(checksum, self.fetcher.cache if self.fetcher else None)
            if checksum.startswith(OLD_CHECKSUM_PREFIX):
                if self.fetcher is None or self.locked_only:
                    hint = f"sigil.lock uses an older checksum format; {FETCH_HINT} to lock it again"
                    return Package(dependency.name, None, dependency.git_source, None, None, (), hint), None, None
                # The locked commit still pins the files; only their checksum is computed again.
                checksum, folder = self._materialize(dependency, origin, commit)
            elif folder is None and self.fetcher is not None:
                fetched, folder = self._materialize(dependency, origin, commit)
                if fetched != checksum:
                    raise self._fail(
                        f"checksum of package '{dependency.name}' changed: sigil.lock has {checksum}, "
                        f"the fetched files have {fetched}",
                        dependency,
                        origin,
                        NOT_FETCHED,
                    )
        elif self.fetcher is None or self.locked_only:
            return self._unlocked(dependency, origin, dependency.git_source), None, None
        else:
            commit, version = self._choose_commit(dependency, origin)
            checksum, folder = self._materialize(dependency, origin, commit)
        source = f"{dependency.git_source}#{commit}"
        if folder is None:
            hint = f"package '{dependency.name}' is not fetched; {FETCH_HINT}"
            text = format_version(version) if version else None
            return Package(dependency.name, text, source, checksum, None, (), hint), None, None
        return self._fetched_package(dependency, origin, version, source, checksum, folder)

    def _unlocked(self, dependency: Dependency, origin: _Origin, source: str) -> Package:
        """A package that the lock file does not name, or names in a way that `dependency` does not accept."""
        entry = self.lock.get(dependency.name)
        if not self.locked_only:
            hint = f"package '{dependency.name}' has no matching lock entry; {FETCH_HINT}"
        elif entry is None:
            hint = f"'{dependency.name}' is not locked"
        else:
            wanted = f"{dependency.version.text} from {source}" if dependency.version is not None else source
            manifest = os.path.relpath(origin.display, self.base) if os.path.isabs(origin.display) else origin.display
            hint = f"'{dependency.name}' is locked as {entry.label}, but {manifest} requires {wanted}"
        return Package(dependency.name, None, source, None, None, (), hint)

    def _fetched_package(
        self,
        dependency: Dependency,
        origin: _Origin,
        version: Version | None,
        source: str,
        checksum: str,
        folder: Path,
        repository: str | None = None,
        index: str | None = None,
    ) -> tuple[Package, Manifest, _Origin]:
        # Online, a cached tree is hashed again before use, so a file changed in the cache is caught. Offline
        # (`--check` on every keystroke) trusts the cache.
        if self.fetcher is not None and tree_checksum(folder) != checksum:
            raise self._fail(
                f"the cached files of package '{dependency.name}' at {folder} do not match {checksum}; "
                "delete that folder and run the command again",
                dependency,
                origin,
                NOT_FETCHED,
            )
        display = f"<{dependency.name}>/{PROJECT_FILE}"
        manifest = self._package_manifest(folder, display, dependency, origin)
        if version is None and manifest.version is not None:
            version = parse_version(manifest.version)
        text = format_version(version) if version else manifest.version
        package = Package(dependency.name, text, source, checksum, folder, _names(manifest), repository=repository)
        return package, manifest, _Origin(display, None, index)

    def _select_registry(
        self, dependency: Dependency, origin: _Origin
    ) -> tuple[Package, Manifest | None, _Origin | None]:
        """A version from one index (see `_index_url`), and never another."""
        index = self._index_url(dependency, origin)
        if index is None:
            hint = NO_INDEX.format(config=config_path())
            return Package(dependency.name, None, "registry", None, None, (), hint), None, None
        locked = self._locked(dependency, f"registry+{index}")
        if locked is not None:
            assert locked.repository is not None and locked.checksum is not None and locked.version is not None
            url, _, commit = locked.repository.rpartition("#")
            entry = IndexEntry(locked.version, url, "", commit, locked.checksum)
            source = locked.source
        elif self.fetcher is None or self.locked_only:
            return self._unlocked(dependency, origin, f"registry+{index}"), None, None
        else:
            index_commit, entries = self._index(dependency, origin, index)
            entry = self._choose_entry(dependency, origin, index, entries)
            source = f"registry+{index}#{index_commit}"
        repository = f"{entry.git}#{entry.commit}"
        folder = cached_tree(entry.checksum, self.fetcher.cache if self.fetcher else None)
        if locked is not None and self.fetcher is not None and (folder is None or self.verify_lock):
            self._check_lock(dependency, origin, index, locked, entry)
            self._warn_if_yanked(dependency, origin, index, entry)
        if folder is None and self.fetcher is None:
            hint = f"package '{dependency.name}' is not fetched; {FETCH_HINT}"
            package = Package(dependency.name, entry.version, source, entry.checksum, None, (), hint, repository)
            return package, None, None
        if folder is None:
            fetched, folder = self._materialize(dependency, origin, entry.commit, entry.git)
            if fetched != entry.checksum:
                where = "sigil.lock" if locked is not None else f"the index {index}"
                raise self._fail(
                    f"checksum of package '{dependency.name}' does not match: {where} has {entry.checksum}, "
                    f"the fetched files have {fetched}",
                    dependency,
                    origin,
                    NOT_FETCHED,
                )
        version = entry.parsed_version
        return self._fetched_package(dependency, origin, version, source, entry.checksum, folder, repository, index)

    def _check_lock(
        self, dependency: Dependency, origin: _Origin, index: str, locked: LockEntry, entry: IndexEntry
    ) -> None:
        """The lock must name a version that its index listed at the locked commit, with the same repository and
        files: an edited sigil.lock must not redirect a registry package to another repository."""
        assert locked.commit is not None
        listed = self._index(dependency, origin, index, locked.commit)[1]
        if entry not in [IndexEntry(item.version, item.git, "", item.commit, item.checksum) for item in listed]:
            raise self._fail(
                f"sigil.lock does not match the index {index} for package '{dependency.name}' {entry.version}",
                dependency,
                origin,
                NOT_FETCHED,
            )

    def _warn_if_yanked(self, dependency: Dependency, origin: _Origin, index: str, entry: IndexEntry) -> None:
        """A lock file outlives a yank, but its user should know. Without the network there is nothing to say."""
        try:
            listed = self._index(dependency, origin, index)[1]
        except PackageError:
            return
        if any(item.yanked and item.version == entry.version for item in listed):
            self.warn(
                f"'{dependency.name}' {entry.version} was yanked from the index {index}; "
                f"run `sigil update {dependency.name}` to choose another version"
            )

    def _index_url(self, dependency: Dependency, origin: _Origin) -> str | None:
        """The one index of a registry dependency: the one it names, else its declarer's index, else the default.

        A package from an index resolves its bare versions through that same index, never the default of the
        user who builds: a private package must not pull a public package that happens to share a name.
        """
        if dependency.index is not None:
            return dependency.index
        if origin.index is not None:
            return origin.index
        if self._default_index is None:
            self._default_index = (default_index(),)
        index = self._default_index[0]
        if index is None and self.fetcher is not None:
            raise self._fail(
                f"dependency '{dependency.name}': {NO_INDEX.format(config=config_path())}", dependency, origin, INVALID
            )
        return index

    def _index(
        self, dependency: Dependency, origin: _Origin, index: str, commit: str | None = None
    ) -> tuple[str, list[IndexEntry]]:
        """Read the index file of `dependency` at `commit`, or at the index's current commit."""
        assert self.fetcher is not None
        try:
            commit, data = self.fetcher.index_file(index, index_file_name(dependency.name), commit)
        except (GitError, OSError) as error:
            raise self._fail(f"cannot fetch the index {index}: {error}", dependency, origin, NOT_FETCHED) from None
        if data is None:
            # No fallback to another index: a name missing here must not be taken from anywhere else.
            raise self._fail(
                f"package '{dependency.name}' is not in the index {index}", dependency, origin, NOT_FETCHED
            )
        display = f"{index}/{index_file_name(dependency.name)}"
        try:
            entries = parse_index(data.decode("utf-8"), dependency.name, display)
        except UnicodeError as error:
            raise self._fail(f"cannot read {display}: {error}", dependency, origin, INVALID) from None
        if not is_local_url(index) and any(is_local_url(entry.git) for entry in entries):
            raise self._fail(f"{display} names a local repository", dependency, origin, INVALID)
        self.indexes[dependency.name] = entries
        return commit, entries

    def _choose_entry(
        self, dependency: Dependency, origin: _Origin, index: str, entries: list[IndexEntry]
    ) -> IndexEntry:
        pin = self.pins.get(dependency.name)
        assert dependency.version is not None
        matching = [
            entry
            for entry in entries
            if entry.parsed_version in dependency.version and pin in (None, entry.parsed_version)
        ]
        if matching and all(entry.yanked for entry in matching):
            versions = ", ".join(entry.version for entry in matching)
            raise self._fail(
                f"every version of '{dependency.name}' in the index {index} that matches "
                f"'{dependency.version.text}' is yanked: {versions}",
                dependency,
                origin,
                CONFLICT,
            )
        matching = [entry for entry in matching if not entry.yanked]
        if not matching:
            raise self._fail(
                f"no version of '{dependency.name}' in the index {index} matches '{dependency.version.text}'",
                dependency,
                origin,
                CONFLICT,
            )
        return max(matching, key=lambda entry: entry.parsed_version)

    def _locked(self, dependency: Dependency, source: str) -> LockEntry | None:
        """The lock entry from `source` that still satisfies `dependency`, unless resolution pinned another version."""
        entry = self.lock.get(dependency.name)
        if entry is None or entry.commit is None or entry.source.rpartition("#")[0] != source:
            return None
        version = parse_version(entry.version) if entry.version else None
        if dependency.tag is None and dependency.rev is None:
            assert dependency.version is not None
            if version is None or version not in dependency.version:
                return None
        pin = self.pins.get(dependency.name)
        return None if pin is not None and pin != version else entry

    def _choose_commit(self, dependency: Dependency, origin: _Origin) -> tuple[str, Version | None]:
        assert self.fetcher is not None and dependency.git is not None
        try:
            if dependency.tag is not None or dependency.rev is not None:
                ref = dependency.tag if dependency.tag is not None else dependency.rev
                assert ref is not None
                if dependency.tag is not None:
                    ref = f"refs/tags/{ref}"
                return self.fetcher.commit(dependency.git, ref), tag_version(dependency.tag or "")
            tags = self.fetcher.tags(dependency.git)
        except (GitError, OSError) as error:
            raise self._fail(
                f"cannot fetch package '{dependency.name}': {error}", dependency, origin, NOT_FETCHED
            ) from None
        pin = self.pins.get(dependency.name)
        assert dependency.version is not None
        matching = [version for version in tags if version in dependency.version and pin in (None, version)]
        if not matching:
            raise self._fail(
                f"no vX.Y.Z tag of '{dependency.git}' matches '{dependency.version.text}'",
                dependency,
                origin,
                CONFLICT,
            )
        best = max(matching)
        return tags[best][1], best

    def _materialize(
        self, dependency: Dependency, origin: _Origin, commit: str, url: str | None = None
    ) -> tuple[str, Path]:
        url = url or dependency.git
        assert self.fetcher is not None and url is not None
        try:
            return self.fetcher.materialize(url, commit, dependency.folder)
        except (GitError, OSError) as error:
            raise self._fail(
                f"cannot fetch package '{dependency.name}': {error}", dependency, origin, NOT_FETCHED
            ) from None

    def _check_same(self, dependency: Dependency, origin: _Origin, existing: Package) -> None:
        """One version per package: a second requirement must accept the package already chosen."""
        # The source of a package without a lock entry has no commit, and its version is not known.
        chosen_from = existing.source.rpartition("#")[0] or existing.source
        if dependency.path is not None:
            wanted = self._path_source(dependency, origin)[0]
            accepted = existing.source == wanted
        elif dependency.git is None:
            index = self._index_url(dependency, origin)
            assert dependency.version is not None
            wanted = f"{dependency.version.text} from the index {index or '(none configured)'}"
            version = parse_version(existing.version) if existing.version else None
            same_index = chosen_from in (f"registry+{index}", "registry")
            accepted = same_index and (version is None or version in dependency.version)
            if not accepted and same_index and index is not None:
                self._restart_with_common_version(dependency, origin, index)
        elif dependency.tag is not None or dependency.rev is not None:
            wanted = dependency.git_source
            accepted = chosen_from == wanted
        else:
            assert dependency.version is not None
            place = f" folder '{dependency.folder}'" if dependency.folder is not None else ""
            wanted = f"{dependency.git}{place} {dependency.version.text}"
            version = parse_version(existing.version) if existing.version else None
            same_repository = chosen_from == dependency.git_source or chosen_from.startswith(
                tuple(f"{dependency.git_source}{dependency.source_separator}{key}=" for key in ("tag", "rev"))
            )
            unknown = existing.version is None and existing.missing is not None
            accepted = same_repository and (unknown or (version is not None and version in dependency.version))
            if not accepted and chosen_from == dependency.git_source:
                self._restart_with_common_version(dependency, origin)
        if not accepted:
            chosen = f"{existing.version} from {existing.source}" if existing.version else existing.source
            raise self._fail(
                f"version conflict for package '{dependency.name}': this requires {wanted}, "
                f"but another requirement chose {chosen}",
                dependency,
                origin,
                CONFLICT,
            )

    def _restart_with_common_version(self, dependency: Dependency, origin: _Origin, index: str = "") -> None:
        """Online, look for a version that every range of `dependency` accepts and start again with it."""
        if self.fetcher is None or self.locked_only:
            return
        if dependency.git is None:
            entries = self.indexes.get(dependency.name)
            if entries is None:
                try:
                    entries = self._index(dependency, origin, index)[1]
                except PackageError:
                    return
            versions = [entry.parsed_version for entry in entries if not entry.yanked]
        else:
            try:
                versions = list(self.fetcher.tags(dependency.git))
            except (GitError, OSError):
                return
        ranges = [required.version for required in self.ranges.get(dependency.name, [])]
        common = [
            version for version in versions if all(required is not None and version in required for required in ranges)
        ]
        if common and self.pins.get(dependency.name) != max(common):
            raise _Restart(dependency.name, max(common))


def is_local_url(url: str) -> bool:
    """A git URL that names this machine: a `file:` URL or an absolute path."""
    return url.lower().startswith("file:") or Path(url).is_absolute()


def _names(manifest: Manifest) -> tuple[str, ...]:
    return tuple(dependency.name for dependency in manifest.dependencies)
