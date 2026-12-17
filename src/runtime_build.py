"""Build and cache the native C runtime within a CLI build directory."""

import os
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory


def _runtime_key(
    compile_command: list[str], sources: list[Path], run_command: Callable[[list[str]], CompletedProcess[str]]
) -> str:
    compiler = Path(compile_command[0]).resolve(strict=True)
    identity = compiler.stat()
    # The verbose probe includes the compiler version, target and effective
    # options. Preprocessed output also covers system headers and include paths.
    expanded = run_command([*compile_command, "-E", "-v", *map(str, sources)])
    digest = sha256(repr((compile_command, compiler, identity.st_dev, identity.st_ino, identity.st_ctime_ns)).encode())
    digest.update(expanded.stderr.encode())
    digest.update(expanded.stdout.encode())
    headers = {header for directory in {source.parent for source in sources} for header in directory.rglob("*.h")}
    for path in sorted(set(sources) | headers):
        digest.update(os.fsencode(path) + b"\0" + sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def cached_runtime_inputs(
    inputs: list[str],
    build_dir: Path,
    compiler: str,
    run_command: Callable[[list[str]], CompletedProcess[str]],
) -> list[str]:
    """Return cached runtime objects, preserving externally supplied link inputs."""
    if os.name != "posix" or not inputs or any(Path(path).suffix != ".c" for path in inputs):
        return inputs
    executable = which(compiler)
    if executable is None:
        return inputs  # Let the link command report the missing compiler.

    from fcntl import LOCK_EX, flock

    compile_command = [os.path.abspath(executable), "-c"]
    sources = [Path(path).absolute() for path in inputs]
    cache = build_dir / ".sigil-runtime"
    cache.mkdir(exist_ok=True)
    lock = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flock(lock, LOCK_EX)
        key = _runtime_key(compile_command, sources, run_command)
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
            if key != _runtime_key(compile_command, sources, run_command):
                raise OSError("runtime inputs changed during compilation; retry the build")
            # Publish only after every compile succeeds, while still holding the
            # lock. An incomplete entry is rebuilt before any linker can use it.
            entry.mkdir(exist_ok=True)
            for obj, destination in zip(staged, objects, strict=True):
                obj.replace(destination)
        return list(map(str, objects))
    finally:
        os.close(lock)
