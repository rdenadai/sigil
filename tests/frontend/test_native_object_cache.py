"""Check object cache hits, invalidation and recovery through the native CLI."""

from ctypes.util import find_library
import os
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def cached_compiler(native_codegen: Path, tmp_path: Path) -> tuple[Path, dict[str, str], Path]:
    archive = Path(os.environ.get("SIGIL_RUNTIME_ARCHIVE", f"{native_codegen.resolve()}.runtime.a")).resolve()
    if not archive.is_file():
        pytest.skip("requires a native compiler bootstrapped with --with-runtime")
    tools = tmp_path / "tools"
    tools.mkdir()
    for executable in ("cc", "as", "ld", "ar"):
        resolved = shutil.which(executable)
        if resolved is None:
            pytest.skip(f"the native compiler needs {executable}")
        (tools / executable).symlink_to(resolved)
    environment = {
        "HOME": str(tmp_path),
        "PATH": str(tools),
        "SIGIL_RUNTIME_ARCHIVE": str(archive),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
    }
    # Portable bundles rely on the host loader for LLVM, including private installations.
    if "LD_LIBRARY_PATH" in os.environ:
        environment["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    cache = tmp_path / "cache" / "sigil" / "native-build" / "objects-v1"
    return native_codegen, environment, cache


def run_cached(
    compiler: tuple[Path, dict[str, str], Path], folder: Path, *args: str
) -> subprocess.CompletedProcess[str]:
    executable, environment, _ = compiler
    return subprocess.run(
        [executable, *args],
        cwd=folder,
        env=environment,
        capture_output=True,
        text=True,
        timeout=40,
    )


def file_identity(filename: Path) -> tuple[int, int]:
    info = filename.stat()
    return info.st_ino, info.st_mtime_ns


@pytest.mark.e2e
def test_native_object_cache_invalidates_transitive_sources_options_and_compiler(
    cached_compiler: tuple[Path, dict[str, str], Path], tmp_path: Path
) -> None:
    directory = tmp_path / "program"
    directory.mkdir()
    source = directory / "main.sl"
    source.write_text("from bridge import get_value\nfn main() -> None:\n    print(get_value())\n")
    (directory / "bridge.sl").write_text(
        "module bridge\nfrom leaf import result\nexport fn get_value() -> int32:\n    return result\n"
    )
    leaf = directory / "leaf.sl"
    leaf.write_text("module leaf\nexport const result = 4\n")
    binary, environment, cache = cached_compiler

    ran = run_cached(cached_compiler, directory, "run", "main.sl")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "4\n", "")
    [initial] = cache.iterdir()
    assert initial.stat().st_mode & 0o777 == 0o600
    warm_version = file_identity(initial)
    cached = run_cached(cached_compiler, directory, "run", "main.sl")
    assert (cached.returncode, cached.stdout, cached.stderr) == (0, "4\n", "")
    assert list(cache.iterdir()) == [initial]
    assert file_identity(initial) == warm_version

    leaf.write_text("module leaf\nexport const result = 8\n")
    changed = run_cached(cached_compiler, directory, "run", "main.sl")
    assert (changed.returncode, changed.stdout, changed.stderr) == (0, "8\n", "")
    assert len(list(cache.iterdir())) == 2
    assert file_identity(initial) == warm_version

    optimized = run_cached(cached_compiler, directory, "run", "--optimize", "main.sl")
    assert (optimized.returncode, optimized.stdout, optimized.stderr) == (0, "8\n", "")
    assert len(list(cache.iterdir())) == 3
    existing = {path.name: file_identity(path) for path in cache.iterdir()}
    retained = run_cached(cached_compiler, directory, "build", "--keep-intermediates", "--optimize", "main.sl")
    assert (retained.returncode, retained.stderr) == (0, "")
    assert {item.name for item in (directory / "build").iterdir()} == {"main", "main.ll", "main.o", "main_opt.ll"}
    assert {path.name: file_identity(path) for path in cache.iterdir()} == existing

    other_binary = tmp_path / "sigil-other"
    shutil.copy(binary, other_binary)
    with other_binary.open("ab") as output:
        output.write(b"cache identity fixture\n")
    alternate = run_cached((other_binary, environment, cache), directory, "run", "main.sl")
    assert (alternate.returncode, alternate.stdout, alternate.stderr) == (0, "8\n", "")
    assert len(list(cache.iterdir())) == 4

    leaf.write_text("module leaf\nexport const result: int32 = 'broken'\n")
    denied = run_cached(cached_compiler, directory, "run", "main.sl")
    assert denied.returncode == 1
    assert "leaf.sl" in denied.stderr
    assert denied.stdout == ""
    assert len(list(cache.iterdir())) == 4


@pytest.mark.e2e
def test_native_run_relinks_c_inputs_and_rebuilds_a_corrupt_cached_object(
    cached_compiler: tuple[Path, dict[str, str], Path], tmp_path: Path
) -> None:
    directory = tmp_path / "project"
    directory.mkdir()
    source = directory / "main.sl"
    source.write_text("extern 'C' fn answer() -> int32\nfn main() -> None:\n    unsafe:\n        print(answer())\n")
    link_input = directory / "link input.c"
    link_input.write_text("int answer(void) { return 17; }")
    flag = f"--link-arg={link_input}"
    _, _, cache = cached_compiler

    built = run_cached(cached_compiler, directory, "run", flag, "main.sl")
    assert (built.returncode, built.stdout, built.stderr) == (0, "17\n", "")
    [entry] = cache.iterdir()
    original = entry.read_bytes()
    before = file_identity(entry)
    link_input.write_text("int answer(void) { return 29; }")
    relinked = run_cached(cached_compiler, directory, "run", flag, "main.sl")
    assert (relinked.returncode, relinked.stdout, relinked.stderr) == (0, "29\n", "")
    assert list(cache.iterdir()) == [entry]
    assert file_identity(entry) == before

    entry.write_bytes(original[:-1] + bytes([original[-1] ^ 0xFF]))
    repaired = run_cached(cached_compiler, directory, "run", flag, "main.sl")
    assert (repaired.returncode, repaired.stdout, repaired.stderr) == (0, "29\n", "")
    assert list(cache.iterdir()) == [entry]
    assert entry.read_bytes() == original
    recovered = file_identity(entry)
    assert recovered != before
    assert run_cached(cached_compiler, directory, "run", flag, "main.sl").returncode == 0
    assert file_identity(entry) == recovered

    unrelated = tmp_path / "unrelated.txt"
    unrelated.write_text("not an object cache entry")
    entry.unlink()
    entry.symlink_to(unrelated)
    replaced = run_cached(cached_compiler, directory, "run", flag, "main.sl")
    assert (replaced.returncode, replaced.stdout, replaced.stderr) == (0, "29\n", "")
    assert unrelated.read_text() == "not an object cache entry"
    assert not entry.is_symlink() and entry.read_bytes() == original


@pytest.mark.e2e
def test_native_run_compiles_when_the_cache_cannot_be_written(
    cached_compiler: tuple[Path, dict[str, str], Path], tmp_path: Path
) -> None:
    _, _, cache = cached_compiler
    cache.parent.mkdir(parents=True)
    cache.write_text("already a file")
    source = tmp_path / "main.sl"
    source.write_text("fn main() -> None:\n    print(13)\n")
    result = run_cached(cached_compiler, tmp_path, "run", "main.sl")
    assert (result.returncode, result.stdout, result.stderr) == (0, "13\n", "")
    assert cache.read_text() == "already a file"


@pytest.mark.e2e
def test_parallel_native_builds_publish_one_valid_cache_entry(
    cached_compiler: tuple[Path, dict[str, str], Path], tmp_path: Path
) -> None:
    executable, environment, cache = cached_compiler
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(19)\n")
    builds = [
        subprocess.Popen(
            [executable, "build", "--build-dir", location, "main.sl"],
            cwd=tmp_path,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for location in ("first", "second")
    ]
    try:
        for process in builds:
            output, error = process.communicate(timeout=40)
            assert (process.returncode, output, error) == (0, b"", b"")
    finally:
        for process in builds:
            if process.poll() is None:
                process.kill()
            process.wait()
    [entry] = cache.iterdir()
    before = file_identity(entry)
    warmed = run_cached(cached_compiler, tmp_path, "run", "main.sl")
    assert (warmed.returncode, warmed.stdout, warmed.stderr) == (0, "19\n", "")
    assert list(cache.iterdir()) == [entry]
    assert file_identity(entry) == before


@pytest.mark.e2e
def test_native_build_bypasses_the_cache_with_a_preloaded_library(
    cached_compiler: tuple[Path, dict[str, str], Path], tmp_path: Path
) -> None:
    library = find_library("m")
    if library is None:
        pytest.skip("the system math library is unavailable by name")
    executable, environment, cache = cached_compiler
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(23)\n")
    override = {**environment, "LD_PRELOAD": library}
    result = run_cached((executable, override, cache), tmp_path, "run", "main.sl")
    assert (result.returncode, result.stdout, result.stderr) == (0, "23\n", "")
    assert not cache.exists()
