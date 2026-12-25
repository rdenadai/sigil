"""Fetch git packages with the system `git` into the content-addressed cache at `$XDG_CACHE_HOME/sigil`.

Layout: `git/<sha256 of the URL>` holds a bare mirror of each repository, `src/<checksum>` the files of one
commit, and `tmp/` the trees being written. Files are written as the commit stores them, from `ls-tree` and
`cat-file`: `git archive` or a checkout would apply `.gitattributes` and the user's git config (line endings,
`export-subst`, smudge filters), so the checksum would change with the machine. A tree moves into `src/` in one rename, so a folder there is
always complete. Nothing in this module runs during `--check`; it only reads `src/` through `cached_tree`.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkdtemp

from src.packages.version import Version, tag_version

GIT_TIMEOUT = 600
# The prefix names the checksum algorithm; `sha256:` was an earlier one, whose locks must be fetched again.
CHECKSUM_PREFIX = "sha256v2:"
OLD_CHECKSUM_PREFIX = "sha256:"
# Transport helpers such as ext:: run commands, so they stay off whatever the user's git config allows.
# A redirect could take an https fetch to another host, or to plain http.
_GIT_CONFIG = (
    "-c",
    "protocol.ext.allow=never",
    "-c",
    "protocol.fd.allow=never",
    "-c",
    "core.autocrlf=false",
    "-c",
    "http.followRedirects=false",
)


class GitError(Exception):
    pass


def cache_root() -> Path:
    """Return `$XDG_CACHE_HOME/sigil`, or `~/.cache/sigil` when the variable is unset or relative."""
    configured = os.environ.get("XDG_CACHE_HOME", "")
    base = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / ".cache"
    return base / "sigil"


def cached_tree(checksum: str, cache: Path | None = None) -> Path | None:
    """Return the cached files of the tree with this checksum, or None; this only reads the filesystem."""
    folder = (cache or cache_root()) / "src" / checksum.removeprefix(CHECKSUM_PREFIX)
    try:
        return folder.resolve(strict=True) if folder.is_dir() and not folder.is_symlink() else None
    except OSError:
        return None


def tree_checksum(directory: Path) -> str:
    """Hash a file tree: for each entry in path order, its relative POSIX path (length first), kind, mode, and the
    SHA-256 of its content or link target.

    Every field has a fixed length or a length prefix, so two different trees never feed the same bytes to the
    hash. `.git` folders are left out, so a checkout and an archive of one commit hash the same.
    """
    entries: list[tuple[bytes, bytes]] = []
    for folder, subfolders, files in os.walk(directory):
        subfolders[:] = [name for name in subfolders if name != ".git"]
        base = Path(folder)
        for name in [*files, *(name for name in subfolders if (base / name).is_symlink())]:
            path = base / name
            relative = path.relative_to(directory).as_posix().encode()
            if path.is_symlink():
                kind, payload = b"L000", os.fsencode(os.readlink(path))
            else:
                kind, payload = (b"F755" if path.stat().st_mode & 0o100 else b"F644"), path.read_bytes()
            entries.append((relative, kind + hashlib.sha256(payload).digest()))
    digest = hashlib.sha256()
    for relative, content in sorted(entries):
        digest.update(len(relative).to_bytes(4, "big") + relative + content)
    return CHECKSUM_PREFIX + digest.hexdigest()


def git_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """The environment of git: it never prompts, and ssh fails instead of asking for a password or a host key."""
    result = {**environment, "GIT_TERMINAL_PROMPT": "0"}
    if "GIT_SSH_COMMAND" not in environment and "GIT_SSH" not in environment:
        result["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return result


def run_git(*arguments: str, feed: bytes | None = None) -> bytes:
    """Run `git` with list arguments, never through a shell; raise GitError with its last line of errors."""
    try:
        result = subprocess.run(
            ["git", *_GIT_CONFIG, *arguments],
            capture_output=True,
            input=feed,
            check=False,
            timeout=GIT_TIMEOUT,
            env=git_environment(os.environ),
        )
    except FileNotFoundError:
        raise GitError("git is not installed") from None
    except subprocess.TimeoutExpired:
        raise GitError(f"git {arguments[0]} timed out") from None
    if result.returncode != 0:
        lines = result.stderr.decode(errors="replace").strip().splitlines()
        raise GitError(lines[-1] if lines else f"git {arguments[0]} failed")
    return result.stdout


class GitFetcher:
    """Run `git` with list arguments, never through a shell, and with `--` before every URL."""

    def __init__(self, cache: Path | None = None) -> None:
        self.cache = cache or cache_root()
        self._fetched: set[str] = set()

    def _git(self, *arguments: str, feed: bytes | None = None) -> bytes:
        return run_git(*arguments, feed=feed)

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

    def index_file(self, url: str, path: str, commit: str | None = None) -> tuple[str, bytes | None]:
        """Return a commit of the index at `url` and its file at `path`, None when the index has no such file.

        Without `commit`, the commit is the current one of the index's default branch, fetched once per run.
        """
        with self._locked(url) as mirror:
            if commit is None or not self._has(mirror, commit):
                self._fetch_index_head(url, mirror)
            commit = self._rev_parse(mirror, commit or "refs/sigil/index")
            if not self._git("--git-dir", str(mirror), "ls-tree", "--end-of-options", commit, path):
                return commit, None
            return commit, self._git("--git-dir", str(mirror), "cat-file", "blob", f"{commit}:{path}")

    def _fetch_index_head(self, url: str, mirror: Path) -> None:
        if f"HEAD {url}" in self._fetched:
            return
        if not (mirror / "HEAD").is_file():
            self._git("init", "--bare", "--quiet", "--", str(mirror))
        self._git("--git-dir", str(mirror), "fetch", "--quiet", "--force", "--", url, "+HEAD:refs/sigil/index")
        self._fetched.add(f"HEAD {url}")

    def _has(self, mirror: Path, commit: str) -> bool:
        try:
            self._rev_parse(mirror, commit)
        except GitError:
            return False
        return True

    def _rev_parse(self, mirror: Path, ref: str) -> str:
        output = self._git(
            "--git-dir", str(mirror), "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"
        )
        return output.decode().strip()

    def materialize(self, url: str, commit: str, folder: str | None = None) -> tuple[str, Path]:
        """Put the files of `commit`, or only those of its `folder`, in the cache; return their checksum and folder."""
        with self._locked(url) as mirror:
            try:
                self._rev_parse(mirror, commit)
            except GitError:
                self._update(url, mirror)
            files = self._files(mirror, commit if folder is None else self._subtree(mirror, commit, folder))
        staging_root = self.cache / "tmp"
        staging_root.mkdir(parents=True, exist_ok=True)
        staging = Path(mkdtemp(dir=staging_root))
        try:
            _write_tree(staging, files)
            checksum = tree_checksum(staging)
            target = self.cache / "src" / checksum.removeprefix(CHECKSUM_PREFIX)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                staging.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return checksum, target.resolve()

    def _subtree(self, mirror: Path, commit: str, folder: str) -> str:
        """Name the tree of `folder` in `commit`. Git follows no symbolic link in such a name."""
        tree = f"{commit}:{folder}"
        try:
            kind = self._git("--git-dir", str(mirror), "cat-file", "-t", tree).decode().strip()
        except GitError:
            raise GitError(f"the repository has no folder '{folder}' at commit {commit[:12]}") from None
        if kind != "tree":
            raise GitError(f"'{folder}' is a file or a symbolic link in the repository, not a folder")
        return tree

    def _files(self, mirror: Path, tree: str) -> list[tuple[str, str, bytes]]:
        """Return the mode, path, and stored bytes of every file of `tree`, which may name a commit; submodules are
        left out."""
        listing = self._git("--git-dir", str(mirror), "ls-tree", "-r", "-z", "--full-tree", "--end-of-options", tree)
        entries: list[tuple[str, str, str]] = []
        for record in filter(None, listing.split(b"\0")):
            header, _, raw_path = record.partition(b"\t")
            mode, kind, blob = header.decode().split(" ")
            if kind == "blob":
                entries.append((mode, os.fsdecode(raw_path), blob))
        batch = self._git(
            "--git-dir", str(mirror), "cat-file", "--batch", feed="".join(f"{blob}\n" for *_, blob in entries).encode()
        )
        files: list[tuple[str, str, bytes]] = []
        position = 0
        for mode, path, _ in entries:
            end = batch.index(b"\n", position)
            size = int(batch[position:end].split(b" ")[2])
            files.append((mode, path, batch[end + 1 : end + 1 + size]))
            position = end + 2 + size
        return files


def _write_tree(folder: Path, files: list[tuple[str, str, bytes]]) -> None:
    """Write files under `folder`, refusing any path or symlink that would reach outside it."""
    links: set[str] = set()
    for mode, path, content in files:
        parts = path.split("/")
        inside_link = any("/".join(parts[:index]) in links for index in range(1, len(parts)))
        if inside_link or any(part in {"", ".", ".."} or part.lower() == ".git" for part in parts):
            raise GitError(f"refusing to write '{path}'")
        target = folder.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "120000":
            link = os.fsdecode(content)
            reached = os.path.normpath(os.path.join(os.path.dirname(path), link))
            if os.path.isabs(link) or reached == ".." or reached.startswith("../"):
                raise GitError(f"refusing to write '{path}': its link '{link}' leaves the package")
            os.symlink(link, target)
            links.add(path)
        else:
            target.write_bytes(content)
            if mode == "100755":
                target.chmod(0o755)
