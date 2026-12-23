"""`sigil publish`: add the tagged version of a project to a local clone of a registry index, without any web API.

Publishing writes and commits one index file; pushing the commit is left to the user, whose git credentials
the index host checks. The entry's checksum is computed from the tagged commit as git stores it, the same way a
consumer computes it after fetching, so the two always agree.
"""

from __future__ import annotations

import hashlib
import shutil
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory

from src.cli.project import Project, find_project, source_files
from src.packages.git import GitError, GitFetcher, cache_root, run_git
from src.packages.lock import replace_text
from src.packages.manifest import PROJECT_FILE, git_url_problem
from src.packages.model import PackageError
from src.packages.resolve import is_local_url
from src.packages.registry import IndexEntry, default_index, index_file_name, parse_index, render_index
from src.packages.version import parse_version


def publish(args: Namespace) -> int:
    """Validate the project at `args.target`, then commit its index entry; return the exit status."""
    project = find_project(args.target)
    if project is None or project.root != args.target.resolve():
        raise PackageError(f"no {PROJECT_FILE} in '{args.target}'", str(args.target), code=None)
    if project.name is None:
        raise PackageError("a workspace has no package to publish", PROJECT_FILE, code=None)
    version = project.version or ""
    if parse_version(version) is None:
        raise PackageError("[package] version must be a release version X.Y.Z to publish", PROJECT_FILE, code=None)
    _check_dependencies(project)
    commit, tag = _tagged_commit(project.root, version)
    url = args.git or _git(project.root, "remote", "get-url", "origin")
    problem = git_url_problem(url)
    if problem is not None:
        raise PackageError(f"package URL: {problem[0]}", PROJECT_FILE, code=problem[1])
    if is_local_url(url):
        # Other machines cannot fetch it, and a resolver refuses it from any index that is not local.
        raise PackageError(f"the index cannot list the local repository '{url}'", PROJECT_FILE, code=None)
    checksum, tree = GitFetcher().materialize(str(project.root), commit)
    if _validate(tree, project.name, run_tests=args.test) != 0:
        return 1
    if _git(project.root, "status", "--porcelain", "--untracked-files=normal"):
        raise PackageError("the git working tree changed while publishing", PROJECT_FILE, code=None)
    index = _index_clone(args.index, project)
    entry = IndexEntry(version, url, tag, commit, checksum)
    _write_entry(index, project.name, entry)
    print(f"Published {project.name} {version} to the index at {index}")
    print(f"Push it with: git -C {index} push")
    return 0


def _check_dependencies(project: Project) -> None:
    """A published package is fetched on other machines, so it may not name anything on this one."""
    assert project.manifest is not None
    for dependency in project.manifest.dependencies:
        source = dependency.path or dependency.git or dependency.index
        if dependency.path is not None or (source is not None and is_local_url(source)):
            raise PackageError(
                f"dependency '{dependency.name}' names a local folder; a published package cannot",
                PROJECT_FILE,
                line=dependency.line,
                code=None,
            )


def _tagged_commit(root: Path, version: str) -> tuple[str, str]:
    """Return the commit of HEAD and its tag `v<version>`; the project must be a clean repository top."""
    try:
        top = Path(_git(root, "rev-parse", "--show-toplevel")).resolve()
    except GitError:
        top = None
    if top != root:
        raise PackageError("the project folder must be the top of a git repository", PROJECT_FILE, code=None)
    if _git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise PackageError("the git working tree is not clean; commit or remove the changes", PROJECT_FILE, code=None)
    tag = f"v{version}"
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
    try:
        tagged = _git(root, "rev-parse", "--verify", "--end-of-options", f"refs/tags/{tag}^{{commit}}")
    except GitError:
        tagged = None
    if tagged != head:
        raise PackageError(f"HEAD must carry the tag {tag}; run `git tag {tag}`", PROJECT_FILE, code=None)
    return head, tag


def _validate(tree: Path, name: str, *, run_tests: bool) -> int:
    """Check every source file of the tagged commit, and with `run_tests` run its tests.

    The work happens on a copy of the files that consumers will fetch, never in the repository: neither a
    change that is not committed nor the lock file that fetching dependencies writes can leak into the result.
    The commands print their own errors.
    """
    from src.cli.command import main as sigil
    from src.packages.commands import prepare

    with TemporaryDirectory() as scratch:
        root = Path(scratch) / name
        shutil.copytree(tree, root, symlinks=True)
        if prepare(root) != 0:
            return 1
        files = source_files(root)
        if not files:
            raise PackageError("the package has no source files", PROJECT_FILE, code=None)
        for path in files:
            if sigil(["check", str(path)]) != 0:
                return 1
        if not run_tests:
            return 0
        return sigil(["test", "--build-dir", str(Path(scratch) / "build"), str(root)])


def _index_clone(value: str, project: Project) -> Path:
    """Return a local clone of the index: the folder `value`, or the cache's clone of the registry it names."""
    if Path(value).is_dir():
        folder = Path(value).resolve()
        try:
            top = Path(_git(folder, "rev-parse", "--show-toplevel")).resolve()
        except GitError:
            top = None
        if top != folder:
            raise PackageError(f"'{value}' is not the top of a git clone of an index", PROJECT_FILE, code=None)
        return folder
    assert project.manifest is not None
    url = default_index() if value == "default" else project.manifest.registries.get(value)
    if url is None:
        raise PackageError(
            f"'{value}' is neither a folder nor a registry; name one from [registries] or configure the default",
            PROJECT_FILE,
            code=None,
        )
    folder = cache_root() / "index" / hashlib.sha256(url.encode()).hexdigest()
    if (folder / ".git").is_dir():
        # A clone with unpushed entries is kept; a pull that is not a fast-forward stops for the user to fix.
        _git(folder, "pull", "--quiet", "--ff-only")
    else:
        folder.parent.mkdir(parents=True, exist_ok=True)
        run_git("clone", "--quiet", "--", url, str(folder))
    return folder


def _write_entry(index: Path, name: str, entry: IndexEntry) -> None:
    path = index / index_file_name(name)
    entries: list[IndexEntry] = []
    if path.is_file() and not path.is_symlink():
        entries = parse_index(path.read_text(encoding="utf-8"), name, str(path))
    elif path.exists() or path.is_symlink():
        raise PackageError(f"'{path}' is not a regular file", str(path), code=None)
    if any(existing.version == entry.version for existing in entries):
        raise PackageError(
            f"{name} {entry.version} is already in the index; versions are immutable", str(path), code=None
        )
    replace_text(path, render_index(name, [*entries, entry]))
    _git(index, "add", "--", path.name)
    _git(index, "commit", "--quiet", "-m", f"publish {name} {entry.version}", "--", path.name)


def _git(folder: Path, *arguments: str) -> str:
    return run_git("-C", str(folder), *arguments).decode().strip()
