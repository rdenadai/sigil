"""Build and cache the native C runtime within a CLI build directory."""

import json
import os
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory

from src.cli.toolchain import is_msvc

# File times advance in steps of a few milliseconds, so a newer file may have changed while it was read.
_SETTLED_NS = 100_000_000
_JOBS = min(8, os.cpu_count() or 1)


def _runtime_headers(sources: list[Path]) -> set[Path]:
    return {header for directory in {source.parent for source in sources} for header in directory.rglob("*.h")}


def _file_states(paths: set[Path]) -> dict[str, list[int]]:
    states = {}
    for path in paths:
        status = path.stat()
        # A program can set the other times, but any write changes ctime.
        states[str(path)] = [status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns]
    return states


def _cached_runtime_keys(
    manifest: Path,
    compile_command: list[str],
    sources: list[Path],
    run_command: Callable[[list[str]], CompletedProcess[str]],
) -> list[str]:
    """Return the key of each source, preprocessing them only when a file they read or the compiler changed.

    The manifest maps every file of the last preprocessing to its state. Reading
    the keys from it skips most of the time of a small build.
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
            return saved["keys"]
    except (OSError, ValueError, KeyError, TypeError):
        pass  # A missing or damaged manifest only costs another preprocessing.

    keys, included = _runtime_keys(compile_command, sources, run_command)
    try:
        states = _file_states(inputs | included)
    except OSError:
        return keys
    if all(state[-1] < started - _SETTLED_NS for state in states.values()):
        staged = manifest.with_suffix(".tmp")
        staged.write_text(
            json.dumps(
                {"command": compile_command, "probe": probe, "compiler": compiler, "files": states, "keys": keys}
            )
        )
        staged.replace(manifest)
    return keys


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


def cached_runtime_inputs(
    inputs: list[str],
    build_dir: Path,
    compiler: str,
    run_command: Callable[[list[str]], CompletedProcess[str]],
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
        keys = _cached_runtime_keys(manifest, compile_command, sources, run_command)
        objects = [cache / f"{key}-{source.stem}.o" for key, source in zip(keys, sources, strict=True)]
        missing = [index for index, obj in enumerate(objects) if obj.is_symlink() or not obj.is_file()]
        if not missing:
            return list(map(str, objects))

        with TemporaryDirectory(dir=cache) as temporary, ThreadPoolExecutor(_JOBS) as jobs:
            staged = {index: Path(temporary) / objects[index].name for index in missing}
            list(
                jobs.map(
                    lambda index: run_command([*compile_command, str(sources[index]), "-o", str(staged[index])]),
                    missing,
                )
            )
            compiled = _runtime_keys(compile_command, [sources[index] for index in missing], run_command)[0]
            if compiled != [keys[index] for index in missing]:
                raise OSError("runtime inputs changed during compilation; retry the build")
            # Publish only after every compile succeeds, while still holding the lock.
            for index, obj in staged.items():
                obj.replace(objects[index])
        return list(map(str, objects))
    finally:
        os.close(lock)
