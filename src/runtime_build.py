"""Build the native C runtime once for each user, and keep its objects.

The objects live in `$XDG_CACHE_HOME/sigil/runtime`, the cache folder of the packages, so every program of a user shares
them. The linker reads them again in each build. So the folder is used only when no other user can write to it or
replace it. Without such a folder, the build folder of the program keeps them.
"""

import json
import os
import re
import stat
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from errno import ENOTSUP
from hashlib import sha256
from pathlib import Path
from shutil import rmtree, which
from subprocess import CompletedProcess
from tempfile import NamedTemporaryFile, TemporaryDirectory

from src.cli.toolchain import is_msvc

# File times advance in steps of a few milliseconds, so a newer file may have changed while it was read.
_SETTLED_NS = 100_000_000
_JOBS = min(8, os.cpu_count() or 1)
# A build renews the time of the files that it uses, and drops the ones that no build used for this long.
_UNUSED_SECONDS = 30 * 24 * 60 * 60
_RENEW_SECONDS = 24 * 60 * 60


def _runtime_headers(sources: list[Path]) -> set[Path]:
    return {header for directory in {source.parent for source in sources} for header in directory.rglob("*.h")}


def _file_states(paths: set[Path]) -> dict[str, list[int]]:
    states = {}
    for path in paths:
        status = path.stat()
        # A program can set the other times, but any write changes ctime.
        states[str(path)] = [status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns]
    return states


@dataclass(frozen=True, slots=True)
class _Request:
    """The compile command and the C sources of a build, with what the compiler says about itself."""

    command: list[str]
    sources: list[Path]
    run: Callable[..., CompletedProcess[str]]
    # The verbose probe shows the compiler version, its options and where it searches for headers.
    probe: str

    def compiler(self) -> dict[str, list[int]]:
        return _file_states({Path(self.command[0]).resolve(strict=True)})

    def manifest(self, cache: Path) -> Path:
        """Programs can need other flags or compilers, so each command has its own manifest."""
        return cache / f"inputs-{sha256(repr(self.command).encode()).hexdigest()[:16]}.json"


@dataclass(frozen=True, slots=True)
class _Manifest:
    """The key of each source that was preprocessed, the state of every file that they read, and the size of each object.

    The keys hold for one state of the compiler and of the files. The name of an object has its key, so its size stays.
    """

    keys: dict[str, str] = field(default_factory=dict)
    files: dict[str, list[int]] = field(default_factory=dict)
    compiler: dict[str, list[int]] = field(default_factory=dict)
    sizes: dict[str, int] = field(default_factory=dict, compare=False)

    def covers(self, sources: list[Path]) -> bool:
        return all(str(source) in self.keys for source in sources)


def _load_manifest(cache: Path, request: _Request) -> _Manifest:
    """Return what is known about the sources, or only the sizes when a file that they read changed since then.

    Reading the keys from the manifest skips most of the time of a small build.
    """
    sizes: dict[str, int] = {}
    try:
        saved = json.loads(request.manifest(cache).read_text())
        sizes = dict(saved["sizes"])
        files = {Path(path) for path in saved["files"]}
        if (
            saved["command"] == request.command
            and saved["probe"] == request.probe
            and saved["compiler"] == request.compiler()
            and _runtime_headers([Path(source) for source in saved["keys"]]) <= files
            and saved["files"] == _file_states(files)
        ):
            return _Manifest(saved["keys"], saved["files"], saved["compiler"], sizes)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # A missing or damaged manifest only costs another build of the runtime.
    return _Manifest(sizes=sizes)


def _save_manifest(cache: Path, request: _Request, known: _Manifest) -> None:
    saved = {"command": request.command, "probe": request.probe, "compiler": known.compiler}
    sizes = {name: size for name, size in known.sizes.items() if (cache / name).exists()}
    with NamedTemporaryFile("w", dir=cache, prefix=".new-", delete=False) as file:
        json.dump({**saved, "files": known.files, "keys": known.keys, "sizes": sizes}, file)
    Path(file.name).replace(request.manifest(cache))


def _find_keys(cache: Path, request: _Request, known: _Manifest) -> _Manifest:
    """Preprocess the sources that have no key yet, and save their keys for the next build."""
    started = time.time_ns()
    compiler = request.compiler()
    sources = [source for source in request.sources if str(source) not in known.keys]
    headers = _runtime_headers(sources)
    keys, included = _runtime_keys(request.command, sources, request.run)
    keys_by_source = {**known.keys, **dict(zip(map(str, sources), keys, strict=True))}
    found = replace(known, keys=keys_by_source, compiler=compiler)
    try:
        found.files.update(_file_states({*sources, *headers, *included}))
    except OSError:
        return found
    if all(state[-1] < started - _SETTLED_NS for state in found.files.values()):
        _save_manifest(cache, request, found)
    return found


def _runtime_keys(
    compile_command: list[str], sources: list[Path], run_command: Callable[[list[str]], CompletedProcess[str]]
) -> tuple[list[str], set[Path]]:
    """Return a digest of everything that decides each object, and the files that the preprocessor read."""
    compiler = Path(compile_command[0]).resolve(strict=True)
    identity = compiler.stat()
    command = repr((compile_command, compiler, identity.st_dev, identity.st_ino, identity.st_ctime_ns)).encode()
    # The verbose probe includes the compiler version, target and effective
    # options. Preprocessed output also covers system headers and include paths.
    with ThreadPoolExecutor(_JOBS) as jobs:
        expanded = list(jobs.map(lambda source: run_command([*compile_command, "-E", "-v", str(source)]), sources))
    keys = []
    included: set[str] = set()
    for source, result in zip(sources, expanded, strict=True):
        digest = sha256(command)
        for part in (os.fsencode(source), result.stderr.encode(), result.stdout.encode()):
            digest.update(sha256(part).digest())
        keys.append(digest.hexdigest())
        # Line markers name each file, except for entries such as "<built-in>".
        included |= set(re.findall(r'^# \d+ "([^<"][^"]*)"', result.stdout, re.MULTILINE))
    return keys, {Path(name).absolute() for name in included}


def _shared_group(group: int) -> bool:
    """Whether a group can have a member other than this user. Many systems give each user a group of their own."""
    from grp import getgrgid
    from pwd import getpwuid

    try:
        user, entry = getpwuid(os.geteuid()), getgrgid(group)
    except KeyError:
        return True
    return group != user.pw_gid or entry.gr_name != user.pw_name or bool(set(entry.gr_mem) - {user.pw_name})


def _has_access_list(folder: Path) -> bool:
    """Whether an access control list can name other users. The group bits then show the most that it gives to them."""
    if sys.platform != "linux":
        return False
    try:
        return "system.posix_acl_access" in os.listxattr(folder)
    except OSError as error:
        return error.errno != ENOTSUP


def _others_can_replace(folder: Path) -> bool:
    """Whether another user can put a file, or another folder, in the place of what this path names."""
    status = folder.lstat()
    if status.st_uid not in {0, os.geteuid()}:
        return True
    if stat.S_ISLNK(status.st_mode):
        return False  # The folder that holds the link decides who can change it.
    if status.st_mode & stat.S_ISVTX:
        return False  # Only the owner of an entry of such a folder can rename it.
    if status.st_mode & 0o002:
        return True
    return bool(status.st_mode & 0o020) and (_shared_group(status.st_gid) or _has_access_list(folder))


def _steps(path: Path) -> Iterator[Path]:
    """Each folder and each link that the system passes to open an absolute path, in order."""
    place = Path("/")
    parts = list(reversed(path.parts))
    while parts:
        step = place / parts.pop()  # The root of an absolute path or link starts again from there.
        if step.name == "..":
            place = place.parent
            continue
        yield step
        if step.is_symlink():
            parts += reversed(step.readlink().parts)
        else:
            place = step


def user_runtime_folder() -> Path | None:
    """The folder of the runtime objects that the programs of this user share, or None when it is not safe or usable."""
    from src.packages.git import cache_root

    if os.name != "posix":
        return None  # Windows has no user of its own to share the objects with.
    try:
        folder = cache_root() / "runtime"
        existing = next(path for path in folder.parents if path.exists())
        if any(map(_others_can_replace, _steps(existing))):
            return None
        for parent in reversed(folder.parents):
            parent.mkdir(mode=0o700, exist_ok=True)
        # Another user can have created one of them first, in a folder such as /tmp.
        if any(map(_others_can_replace, _steps(folder.parent))):
            return None
        folder.mkdir(mode=0o700, exist_ok=True)
        status = folder.lstat()
        private = stat.S_ISDIR(status.st_mode) and status.st_uid == os.geteuid() and not status.st_mode & 0o022
        return folder.resolve() if private and os.access(folder, os.W_OK | os.X_OK) else None
    except (OSError, RuntimeError):  # Path.home() fails for a user without a home folder.
        return None


def cached_runtime_inputs(
    inputs: list[str],
    build_dir: Path,
    compiler: str,
    run_command: Callable[..., CompletedProcess[str]],
    *,
    cflags: Sequence[str] = (),
) -> list[str]:
    """Return cached runtime objects, preserving externally supplied link inputs.

    Each source has an entry of its own, so programs that need different parts of the runtime share the others.
    The cache speaks GCC/Clang (`-E -v`, `-c -o`). cl.exe gets the sources in its link command instead.
    """
    if os.name != "posix" or is_msvc(compiler) or not inputs or any(Path(path).suffix != ".c" for path in inputs):
        return inputs
    executable = which(compiler)
    if executable is None:
        return inputs  # Let the link command report the missing compiler.
    # The compile-time evaluator and `--emit=shared` need position-independent code, so all share one kind of objects.
    # The link leaves out the sections that a program does not need.
    sections = ("-ffunction-sections", "-fdata-sections")
    command = [os.path.abspath(executable), *cflags, "-fPIC", *sections, "-c"]
    probe = run_command([*command, "-E", "-v", "-x", "c", os.devnull]).stderr
    request = _Request(command, [Path(path).absolute() for path in inputs], run_command, probe)
    if (shared := user_runtime_folder()) is not None:
        try:
            return _runtime_objects(shared, request, check=False)
        except OSError:
            pass  # Such as a full disk, or a file system without locks. An error in the sources appears below.
    folder = build_dir / ".sigil-runtime"
    folder.mkdir(exist_ok=True)
    return _runtime_objects(folder, request, check=True)


def link_with_runtime(
    command: list[str], objects: list[str], run_command: Callable[..., CompletedProcess[str]]
) -> CompletedProcess[str]:
    """Run a command that links these runtime objects. When it fails, say how to replace the ones of the shared cache."""
    try:
        return run_command(command)
    except SystemExit:
        shared = user_runtime_folder()
        if shared is not None and any(Path(path).parent == shared for path in objects):
            print(
                f"If the errors are about the C runtime of Sigil, delete the folder {shared} and build again.",
                file=sys.stderr,
            )
        raise


def _runtime_objects(cache: Path, request: _Request, *, check: bool) -> list[str]:
    """Return the objects, and compile what is missing.

    With `check`, a failed compile ends the build; otherwise it raises an OSError.
    """
    from fcntl import LOCK_EX, flock

    # Every file of the cache appears complete, so a build that finds all of them needs no lock.
    # One that finds an old file takes the lock to renew it, because another build may be dropping it.
    known = _load_manifest(cache, request)
    if known.covers(request.sources):
        objects = _object_paths(cache, request, known)
        if not _missing(objects, known) and _recent([request.manifest(cache), *objects]):
            return list(map(str, objects))
    lock = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flock(lock, LOCK_EX)
        known = _load_manifest(cache, request)
        if not known.covers(request.sources):
            known = _find_keys(cache, request, known)
        objects = _object_paths(cache, request, known)
        missing = _missing(objects, known)
        if missing:
            _compile(cache, request, known, objects, missing, check=check)
        _renew(cache, request, objects)
        if missing:
            _drop_unused(cache)
        return list(map(str, objects))
    finally:
        os.close(lock)


def _object_paths(cache: Path, request: _Request, known: _Manifest) -> list[Path]:
    return [cache / f"{known.keys[str(source)]}-{source.stem}.o" for source in request.sources]


def _missing(objects: list[Path], known: _Manifest) -> list[int]:
    """The objects that are not there, or that do not have the size that the compiler gave them."""

    def intact(obj: Path) -> bool:
        try:
            status = obj.lstat()
        except OSError:
            return False
        return stat.S_ISREG(status.st_mode) and status.st_size == known.sizes.get(obj.name)

    return [index for index, obj in enumerate(objects) if not intact(obj)]


def _compile(
    cache: Path, request: _Request, known: _Manifest, objects: list[Path], missing: list[int], *, check: bool
) -> None:
    """Compile the sources of the missing objects, and publish them when all of them compiled."""

    def compile_one(index: int) -> int:
        command = [*request.command, str(request.sources[index]), "-o", str(staged[index])]
        if request.run(command, check=check).returncode != 0:
            raise OSError(f"cannot compile {request.sources[index]} into {cache}")
        # The objects outlive a crash of the machine, and the name of one says nothing about its contents.
        with staged[index].open("rb") as file:
            os.fsync(file.fileno())
            return os.fstat(file.fileno()).st_size

    with TemporaryDirectory(dir=cache, prefix=".new-") as temporary, ThreadPoolExecutor(_JOBS) as jobs:
        staged = {index: Path(temporary) / objects[index].name for index in missing}
        sizes = dict(zip((objects[index].name for index in missing), jobs.map(compile_one, missing), strict=True))
        current = _load_manifest(cache, request)
        if current != known:
            sources = [request.sources[index] for index in missing]
            compiled = _runtime_keys(request.command, sources, request.run)[0]
            if compiled != [known.keys[str(source)] for source in sources]:
                raise OSError("runtime inputs changed during compilation; retry the build")
        for index, obj in staged.items():
            obj.replace(objects[index])
        _save_manifest(cache, request, replace(current, sizes={**current.sizes, **sizes}))


def _recent(paths: list[Path]) -> bool:
    """Whether every file was renewed in the last day, so that no cleanup can take it."""
    oldest = time.time() - _RENEW_SECONDS
    try:
        return all(path.stat().st_mtime >= oldest for path in paths)
    except OSError:
        return False


def _renew(cache: Path, request: _Request, objects: list[Path]) -> None:
    """Renew the time of the old files of a build, so that they stay."""
    for path in (request.manifest(cache), *objects):
        if not _recent([path]):
            os.utime(path)


def _drop_unused(cache: Path) -> None:
    """Drop the objects of old compilers and of old versions of the runtime, and what a stopped build left."""
    oldest = time.time() - _UNUSED_SECONDS
    for path in cache.iterdir():
        try:
            if path.lstat().st_mtime >= oldest:
                continue
            if path.is_dir() and not path.is_symlink():
                rmtree(path, ignore_errors=True)
            else:
                path.unlink()
        except OSError:
            pass
