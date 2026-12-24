"""Build and cache the native C runtime within a CLI build directory."""

import json
import os
import re
import time
from collections.abc import Callable, Sequence
from hashlib import sha256
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory

from src.cli.toolchain import is_msvc

# File times advance in steps of a few milliseconds, so a newer file may have changed while it was read.
_SETTLED_NS = 100_000_000


def _runtime_headers(sources: list[Path]) -> set[Path]:
    return {header for directory in {source.parent for source in sources} for header in directory.rglob("*.h")}


def _file_states(paths: set[Path]) -> dict[str, list[int]]:
    states = {}
    for path in paths:
        status = path.stat()
        # A program can set the other times, but any write changes ctime.
        states[str(path)] = [status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns]
    return states


def _cached_runtime_key(
    manifest: Path,
    compile_command: list[str],
    sources: list[Path],
    run_command: Callable[[list[str]], CompletedProcess[str]],
) -> str:
    """Return the runtime key, preprocessing the sources only when a file they read or the compiler changed.

    The manifest maps every file of the last preprocessing to its state. Reading
    a key from it skips most of the time of a small build.
    """
    started = time.time_ns()
    # The verbose probe shows the compiler version, its options and where it searches for headers.
    probe = run_command([*compile_command, "-E", "-v", "-x", "c", os.devnull]).stderr
    compiler = _file_states({Path(compile_command[0]).resolve(strict=True)})
    inputs = set(sources) | _runtime_headers(sources)
    try:
        saved = json.loads(manifest.read_text())
        files = {Path(path) for path in saved["files"]}
        if (
            saved["command"] == compile_command
            and saved["probe"] == probe
            and saved["compiler"] == compiler
            and inputs <= files
            and saved["files"] == _file_states(files)
        ):
            return saved["key"]
    except (OSError, ValueError, KeyError, TypeError):
        pass  # A missing or damaged manifest only costs another preprocessing.

    key, included = _runtime_key(compile_command, sources, run_command)
    try:
        states = _file_states(inputs | included)
    except OSError:
        return key
    if all(state[-1] < started - _SETTLED_NS for state in states.values()):
        staged = manifest.with_suffix(".tmp")
        staged.write_text(
            json.dumps({"command": compile_command, "probe": probe, "compiler": compiler, "files": states, "key": key})
        )
        staged.replace(manifest)
    return key


def _runtime_key(
    compile_command: list[str], sources: list[Path], run_command: Callable[[list[str]], CompletedProcess[str]]
) -> tuple[str, set[Path]]:
    """Return a digest of everything that decides the objects, and the files that the preprocessor read."""
    compiler = Path(compile_command[0]).resolve(strict=True)
    identity = compiler.stat()
    # The verbose probe includes the compiler version, target and effective
    # options. Preprocessed output also covers system headers and include paths.
    expanded = run_command([*compile_command, "-E", "-v", *map(str, sources)])
    digest = sha256(repr((compile_command, compiler, identity.st_dev, identity.st_ino, identity.st_ctime_ns)).encode())
    digest.update(expanded.stderr.encode())
    digest.update(expanded.stdout.encode())
    for path in sorted(set(sources) | _runtime_headers(sources)):
        digest.update(os.fsencode(path) + b"\0" + sha256(path.read_bytes()).digest())
    # Line markers name each file, except for entries such as "<built-in>".
    included = set(re.findall(r'^# \d+ "([^<"][^"]*)"', expanded.stdout, re.MULTILINE))
    return digest.hexdigest(), {Path(name).absolute() for name in included}


def cached_runtime_inputs(
    inputs: list[str],
    build_dir: Path,
    compiler: str,
    run_command: Callable[[list[str]], CompletedProcess[str]],
    *,
    cflags: Sequence[str] = (),
) -> list[str]:
    """Return cached runtime objects, preserving externally supplied link inputs.

    The cache speaks GCC/Clang (`-E -v`, `-c -o`). cl.exe gets the sources in its link command instead.
    """
    if os.name != "posix" or is_msvc(compiler) or not inputs or any(Path(path).suffix != ".c" for path in inputs):
        return inputs
    executable = which(compiler)
    if executable is None:
        return inputs  # Let the link command report the missing compiler.

    from fcntl import LOCK_EX, flock

    compile_command = [os.path.abspath(executable), *cflags, "-c"]
    sources = [Path(path).absolute() for path in inputs]
    cache = build_dir / ".sigil-runtime"
    cache.mkdir(exist_ok=True)
    lock = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flock(lock, LOCK_EX)
        # Programs of one folder can need other sources or flags, so each combination has its own manifest.
        manifest = cache / f"inputs-{sha256(repr((cflags, sources)).encode()).hexdigest()[:16]}.json"
        key = _cached_runtime_key(manifest, compile_command, sources, run_command)
        entry = cache / key
        if entry.is_symlink():
            raise OSError(f"refusing to use symlinked runtime cache entry '{entry}'")
        # Prefix by input order so sources from different directories can share a stem.
        objects = [entry / f"{index}-{source.stem}.o" for index, source in enumerate(sources)]
        if all(obj.is_file() and not obj.is_symlink() for obj in objects):
            return list(map(str, objects))

        with TemporaryDirectory(dir=cache) as temporary:
            staged = [Path(temporary) / obj.name for obj in objects]
            for source, obj in zip(sources, staged, strict=True):
                run_command([*compile_command, str(source), "-o", str(obj)])
            if key != _runtime_key(compile_command, sources, run_command)[0]:
                raise OSError("runtime inputs changed during compilation; retry the build")
            # Publish only after every compile succeeds, while still holding the
            # lock. An incomplete entry is rebuilt before any linker can use it.
            entry.mkdir(exist_ok=True)
            for obj, destination in zip(staged, objects, strict=True):
                obj.replace(destination)
        return list(map(str, objects))
    finally:
        os.close(lock)
