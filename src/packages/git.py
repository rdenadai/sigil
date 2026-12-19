"""Fetch git packages with the system `git` into the content-addressed cache at `$XDG_CACHE_HOME/sigil`.

Layout: `git/<sha256 of the URL>` holds a bare mirror of each repository, `src/<checksum>` the files of one
commit, and `tmp/` the trees being extracted. A tree moves into `src/` in one rename, so a folder there is
always complete. Nothing in this module runs during `--check`; it only reads `src/` through `cached_tree`.
"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkdtemp

from src.packages.version import Version, tag_version

GIT_TIMEOUT = 600
# Transport helpers such as ext:: run commands, so they stay off whatever the user's git config allows.
_GIT_CONFIG = ("-c", "protocol.ext.allow=never", "-c", "protocol.fd.allow=never", "-c", "core.autocrlf=false")


class GitError(Exception):
    pass


def cache_root() -> Path:
    """Return `$XDG_CACHE_HOME/sigil`, or `~/.cache/sigil` when the variable is unset or relative."""
    configured = os.environ.get("XDG_CACHE_HOME", "")
    base = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / ".cache"
    return base / "sigil"


def cached_tree(checksum: str, cache: Path | None = None) -> Path | None:
    """Return the cached files of the tree with this checksum, or None; this only reads the filesystem."""
    folder = (cache or cache_root()) / "src" / checksum.removeprefix("sha256:")
    try:
        return folder.resolve(strict=True) if folder.is_dir() and not folder.is_symlink() else None
    except OSError:
        return None


def tree_checksum(directory: Path) -> str:
    """Hash a file tree: each file's relative POSIX path and content digest (a symlink's target), in path order.

    `.git` folders are left out, so a checkout and an archive of one commit hash the same.
    """
    entries: list[tuple[str, bytes]] = []
    for folder, subfolders, files in os.walk(directory):
        subfolders[:] = [name for name in subfolders if name != ".git"]
        base = Path(folder)
        for name in [*files, *(name for name in subfolders if (base / name).is_symlink())]:
            path = base / name
            relative = path.relative_to(directory).as_posix()
            if path.is_symlink():
                entries.append((relative, b"L" + os.readlink(path).encode()))
            else:
                entries.append((relative, b"F" + hashlib.sha256(path.read_bytes()).digest()))
    digest = hashlib.sha256()
    for relative, content in sorted(entries):
        digest.update(relative.encode() + b"\0" + content + b"\n")
    return "sha256:" + digest.hexdigest()


class GitFetcher:
    """Run `git` with list arguments, never through a shell, and with `--` before every URL."""

    def __init__(self, cache: Path | None = None) -> None:
        self.cache = cache or cache_root()
        self._fetched: set[str] = set()

    def _git(self, *arguments: str) -> bytes:
        environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            result = subprocess.run(
                ["git", *_GIT_CONFIG, *arguments],
                capture_output=True,
                check=False,
                timeout=GIT_TIMEOUT,
                env=environment,
            )
        except FileNotFoundError:
            raise GitError("git is not installed") from None
        except subprocess.TimeoutExpired:
            raise GitError(f"git {arguments[0]} timed out") from None
        if result.returncode != 0:
            lines = result.stderr.decode(errors="replace").strip().splitlines()
            raise GitError(lines[-1] if lines else f"git {arguments[0]} failed")
        return result.stdout

    def _mirror(self, url: str) -> Path:
        return self.cache / "git" / hashlib.sha256(url.encode()).hexdigest()

    @contextmanager
    def _locked(self, url: str) -> Iterator[Path]:
        """Hold the mirror of `url` for this process; without POSIX locks, fetches are not serialized."""
        mirror = self._mirror(url)
        mirror.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "posix":
            yield mirror
            return
        from fcntl import LOCK_EX, flock

        descriptor = os.open(f"{mirror}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            flock(descriptor, LOCK_EX)
            yield mirror
        finally:
            os.close(descriptor)

    def _update(self, url: str, mirror: Path) -> None:
        """Fetch every branch and tag of `url` into its mirror, once per run."""
        if url in self._fetched:
            return
        if not (mirror / "HEAD").is_file():
            self._git("init", "--bare", "--quiet", "--", str(mirror))
        refs = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
        self._git("--git-dir", str(mirror), "fetch", "--quiet", "--force", "--prune", "--", url, *refs)
        self._fetched.add(url)

    def tags(self, url: str) -> dict[Version, tuple[str, str]]:
        """Return each `vX.Y.Z` tag of `url` by version, with its commit."""
        with self._locked(url) as mirror:
            self._update(url, mirror)
            listing = self._git(
                "--git-dir",
                str(mirror),
                "for-each-ref",
                "--format=%(refname:strip=2)%09%(objectname)%09%(*objectname)",
                "refs/tags",
            )
        found: dict[Version, tuple[str, str]] = {}
        for line in listing.decode().splitlines():
            tag, target, peeled = line.split("\t")
            version = tag_version(tag)
            if version is not None:
                found[version] = (tag, peeled or target)
        return found

    def commit(self, url: str, ref: str) -> str:
        """Return the commit that `ref` (a tag or a revision) names in `url`."""
        with self._locked(url) as mirror:
            self._update(url, mirror)
            return self._rev_parse(mirror, ref)

    def _rev_parse(self, mirror: Path, ref: str) -> str:
        output = self._git(
            "--git-dir", str(mirror), "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"
        )
        return output.decode().strip()

    def materialize(self, url: str, commit: str) -> tuple[str, Path]:
        """Put the files of `commit` in the cache; return their checksum and folder."""
        with self._locked(url) as mirror:
            try:
                self._rev_parse(mirror, commit)
            except GitError:
                self._update(url, mirror)
            archive = self._git("--git-dir", str(mirror), "archive", "--format=tar", "--end-of-options", commit)
        staging_root = self.cache / "tmp"
        staging_root.mkdir(parents=True, exist_ok=True)
        staging = Path(mkdtemp(dir=staging_root))
        try:
            try:
                with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                    # The data filter refuses absolute names, `..`, and links that leave the folder.
                    tar.extractall(staging, filter="data")
            except tarfile.TarError as error:
                raise GitError(f"refusing to extract commit {commit[:12]}: {error}") from None
            checksum = tree_checksum(staging)
            target = self.cache / "src" / checksum.removeprefix("sha256:")
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                staging.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return checksum, target.resolve()
