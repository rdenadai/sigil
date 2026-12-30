from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src import runtime_build
from src.main import c_compiler, run_command
from src.runtime_build import user_runtime_folder
from tests.e2e.native_harness import E2E_SKIP, ROOT, compiler_command


pytestmark = [pytest.mark.e2e, E2E_SKIP, pytest.mark.skipif(os.name != "posix", reason="requires a POSIX toolchain")]

COMPTIME = """fn square(n: int32) -> int32:
    return n * n

const A = comptime square(4)

fn main() -> None:
    print(A + 25)
"""


@pytest.fixture
def runtime_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    compiler = shutil.which(c_compiler())
    if compiler is None:
        pytest.skip("Sigil C compiler is required")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    include = tmp_path / "include"
    include.mkdir()
    (include / "external.h").write_text("#define EXTERNAL 0\n")
    monkeypatch.setenv("CPATH", str(include))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (runtime / "helper.h").write_text("#define VALUE 1\n")
    (runtime / "a.c").write_text("int helper(void) { return 0; }\n")
    (runtime / "b.c").write_text(
        '#include "helper.h"\n#include <external.h>\n#include <stdio.h>\n'
        "int helper(void);\n"
        "void sigil_stack_watch(void) {}\n"  # Every program calls it when it starts.
        'void sigil_print_i32(int n) { printf("%d\\n", n + helper() + VALUE + EXTERNAL + FLAG_VALUE); }\n'
    )
    log = tmp_path / "compile.log"
    failure = tmp_path / "fail"
    full = tmp_path / "full"
    wrapper = tmp_path / c_compiler()
    wrapper.write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        f'  *" -E "*b.c*) echo preprocess >> {shlex.quote(str(tmp_path / "preprocess.log"))} ;;\n'
        '  *" -E "*) ;;\n'
        f'  *" -c "*) echo compile >> {shlex.quote(str(log))}\n'
        f'    case "$*" in *b.c*) if [ -e {shlex.quote(str(failure))} ]; then exit 78; fi ;; esac\n'
        f'    case "$*" in *"-o {tmp_path}/cache/"*) if [ -e {shlex.quote(str(full))} ]; then\n'
        '      echo "No space left on device" >&2; exit 1; fi ;; esac ;;\n'
        "esac\n"
        f'exec {shlex.quote(compiler)} "-DFLAG_VALUE=${{SIGIL_TEST_RUNTIME_FLAG:-0}}" "$@"\n'
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    return runtime, log, wrapper, failure


def _build(source: Path, runtime: Path) -> subprocess.CompletedProcess[str]:
    inputs = [str(runtime / filename) for filename in ("a.c", "b.c")]
    entrypoint = (
        "import sys; from src import main, runtime_sources; "
        f"runtime_sources.runtime_inputs = lambda: {inputs!r}; sys.exit(main.main())"
    )
    return subprocess.run(
        [sys.executable, "-c", entrypoint, str(source), "--run"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_runtime_cache_reuses_objects_and_invalidates_inputs(
    tmp_path: Path, runtime_fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime, log, wrapper, _ = runtime_fixture
    program = tmp_path / "main.sl"
    program.write_text("fn main() -> None:\n    print(7)\n")

    def check(output: str, compilations: int) -> None:
        result = _build(program, runtime)
        assert result.returncode == 0, result.stderr
        assert result.stdout == output
        assert log.exists()
        assert log.read_text().splitlines() == ["compile"] * compilations

    check("8\n", 2)
    check("8\n", 2)
    (runtime / "a.c").write_text("int helper(void) { return 1; }\n")
    check("9\n", 3)  # only the source that changed
    (runtime / "helper.h").write_text("#define VALUE 3\n")
    check("11\n", 4)
    (tmp_path / "include/external.h").write_text("#define EXTERNAL 4\n")
    check("15\n", 5)
    with wrapper.open("a") as handle:
        handle.write("# compiler wrapper changed at the same path\n")
    check("15\n", 7)
    monkeypatch.setenv("SIGIL_TEST_RUNTIME_FLAG", "2")
    check("17\n", 9)


@pytest.mark.skipif(sys.platform != "linux", reason="the option is one of the GNU linker")
def test_a_program_has_only_the_runtime_functions_that_it_reaches(tmp_path: Path, runtime_fixture) -> None:
    runtime = runtime_fixture[0]
    (runtime / "a.c").write_text("int helper(void) { return 0; }\nint not_needed(void) { return 1; }\n")
    program = tmp_path / "main.sl"
    program.write_text("fn main() -> None:\n    print(7)\n")
    result = _build(program, runtime)
    assert (result.returncode, result.stdout) == (0, "8\n"), result.stderr
    names = subprocess.run(["nm", tmp_path / "build/main"], capture_output=True, text=True, check=True).stdout.split()
    assert "helper" in names and "not_needed" not in names


def test_unchanged_runtime_is_not_preprocessed_again(tmp_path: Path, runtime_fixture) -> None:
    runtime, log, _, _ = runtime_fixture
    preprocessed = tmp_path / "preprocess.log"
    program = tmp_path / "main.sl"
    program.write_text("fn main() -> None:\n    print(7)\n")

    def build(output: str) -> int:
        previous = len(preprocessed.read_text().splitlines()) if preprocessed.exists() else 0
        result = _build(program, runtime)
        assert result.returncode == 0, result.stderr
        assert result.stdout == output
        return len(preprocessed.read_text().splitlines()) - previous

    assert build("8\n") == 1  # The states of the files show that the compiler read what the preprocessor did.
    assert build("8\n") == 0

    # The new content has the size and modification time of the old one.
    header = tmp_path / "include/external.h"
    status = header.stat()
    header.write_text("#define EXTERNAL 5\n")
    os.utime(header, ns=(status.st_atime_ns, status.st_mtime_ns))
    assert build("13\n") in {1, 2}  # Twice when the header is so new that its time says nothing.

    [manifest] = (tmp_path / "cache/sigil/runtime").glob("inputs-*.json")
    manifest.write_text("{")
    assert build("13\n") == 1
    assert build("13\n") == 0
    # The manifest also has the sizes of the objects, so without it they compile again.
    assert log.read_text().splitlines() == ["compile"] * 5


def test_runtime_cache_retries_failure_and_shares_concurrent_build(tmp_path: Path, runtime_fixture) -> None:
    runtime, log, _, failure = runtime_fixture
    programs = [tmp_path / f"program{i}.sl" for i in range(2)]
    for program in programs:
        program.write_text("fn main() -> None:\n    print(7)\n")

    failure.touch()
    failed = _build(programs[0], runtime)
    assert failed.returncode == 78, failed.stderr
    assert failed.stderr.count("Error executing command") == 1  # The one of the build folder.
    failure.unlink()
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda path: _build(path, runtime), programs))

    for result in results:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "8\n"
    assert log.read_text().splitlines() == ["compile"] * 6  # Two in each folder, and then two.


def test_a_full_disk_of_the_cache_moves_the_objects_to_the_build_folder(tmp_path: Path, runtime_fixture) -> None:
    runtime, *_ = runtime_fixture
    (tmp_path / "full").touch()
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(7)\n")
    result = _build(tmp_path / "main.sl", runtime)
    assert (result.returncode, result.stdout, result.stderr) == (0, "8\n", "")
    assert len(list((tmp_path / "build/.sigil-runtime").glob("*.o"))) == 2
    assert not list((tmp_path / "cache").rglob("*.o"))


@pytest.mark.parametrize("size", [0, 200])
def test_a_damaged_object_is_compiled_again(tmp_path: Path, runtime_fixture, size: int) -> None:
    runtime, log, *_ = runtime_fixture
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(7)\n")
    assert _build(tmp_path / "main.sl", runtime).returncode == 0
    [damaged] = (tmp_path / "cache/sigil/runtime").glob("*-b.o")
    os.truncate(damaged, size)
    for _ in range(2):
        result = _build(tmp_path / "main.sl", runtime)
        assert (result.returncode, result.stdout) == (0, "8\n"), result.stderr
    assert log.read_text().splitlines() == ["compile"] * 3


def test_a_failed_link_names_the_folder_of_the_objects(tmp_path: Path, runtime_fixture) -> None:
    """The size of an object does not show that other bytes took the place of its own."""
    runtime, *_ = runtime_fixture
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(7)\n")
    assert _build(tmp_path / "main.sl", runtime).returncode == 0
    cache = tmp_path / "cache/sigil/runtime"
    [damaged] = cache.glob("*-b.o")
    damaged.write_bytes(bytes(damaged.stat().st_size))
    result = _build(tmp_path / "main.sl", runtime)
    assert result.returncode != 0
    assert f"delete the folder {cache}" in result.stderr
    shutil.rmtree(cache)
    result = _build(tmp_path / "main.sl", runtime)
    assert (result.returncode, result.stdout) == (0, "8\n"), result.stderr


def _watch_installed_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path | None:
    """A standalone build links the installed archive instead of caching individual C objects."""
    executable = os.environ.get("SIGIL_STANDALONE_E2E")
    if not executable:
        return None
    archive = Path(os.environ.get("SIGIL_RUNTIME_ARCHIVE") or f"{Path(executable).resolve()}.runtime.a")
    assert archive.is_file()
    cc = shutil.which("cc")
    assert cc
    log = tmp_path / "links"
    wrapper = tmp_path / "cc"
    wrapper.write_text(
        "#!/bin/sh\n"
        "count=0\n"
        "for arg do\n"
        '  case "$arg" in\n'
        '    -c|*.c) echo "unexpected source compilation" >&2; exit 77 ;;\n'
        f"    {shlex.quote(str(archive.absolute()))}) count=$((count+1)) ;;\n"
        "  esac\n"
        "done\n"
        f'echo "$count" >> {shlex.quote(str(log))}\n'
        f'exec {shlex.quote(cc)} "$@"\n'
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    return log


def test_programs_with_different_runtime_sources_share_the_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first program needs every source of the second one, and more."""
    # docs/examples/02-intermediate/22-files.sl
    generator = "fn one() -> Iterator[int32]:\n    yield 1\n\n"
    main = "fn main() -> Result[None, PipelineError]:\n    for i in one():\n        print(i)\n"
    (tmp_path / "more.sl").write_text(
        "import std.files.fs as fs\n\n" + generator + main + "    print(fs.exists('.'))\n    return Ok(None)\n"
    )
    (tmp_path / "less.sl").write_text(generator + main + "    return Ok(None)\n")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    links = _watch_installed_runtime(tmp_path, monkeypatch)
    # A process of its own, because the shared test compiler links prebuilt objects.
    for name, output in (("more", "1\ntrue\n"), ("less", "1\n"), ("more", "1\ntrue\n")):
        # Each one has a build folder of its own.
        command = [*compiler_command(legacy=True), str(tmp_path / f"{name}.sl"), "--run", "--build-dir"]
        command.append(str(tmp_path / f"build-{name}"))
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
        assert (result.returncode, result.stdout) == (0, output), result.stderr
    objects = [path.name.partition("-")[2] for path in (tmp_path / "cache/sigil/runtime").glob("*.o")]
    if links is not None:
        assert links.read_text().splitlines() == ["1", "1", "1"]
        assert not objects
        return
    assert objects
    assert len(objects) == len(set(objects)), "a source of both programs was compiled twice"


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
def test_a_comptime_build_compiles_each_source_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, optimize: bool
) -> None:
    """The evaluator loads the objects that the program links, and neither needs the matrix kernels."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (tmp_path / "main.sl").write_text(COMPTIME)
    links = _watch_installed_runtime(tmp_path, monkeypatch)
    command = [*compiler_command(legacy=True), str(tmp_path / "main.sl"), "--run", *["--optimize"] * optimize]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert (result.returncode, result.stdout) == (0, "41\n"), result.stderr
    objects = [path.name.partition("-")[2] for path in (tmp_path / "cache/sigil/runtime").glob("*.o")]
    if links is not None:
        assert links.read_text().splitlines() == ["1"]
        assert not objects
        symbols = subprocess.check_output(["nm", tmp_path / "build/main"], text=True)
        assert "sigil_matrix_operate" not in symbols
        return
    assert len(objects) == len(set(objects))
    assert "lists.o" in objects and "elementwise.o" not in objects


def test_a_check_leaves_the_cache_of_the_user_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (tmp_path / "main.sl").write_text(COMPTIME)
    command = [*compiler_command(legacy=True), str(tmp_path / "main.sl"), "--check"]
    assert subprocess.run(command, cwd=ROOT, capture_output=True, timeout=120).returncode == 0
    assert [path.name for path in tmp_path.iterdir()] == ["main.sl"]


def _open_to_others(cache: Path) -> None:
    (cache / "sigil/runtime").mkdir(parents=True)
    (cache / "sigil/runtime").chmod(0o777)


def _parent_open_to_others(cache: Path) -> None:
    (cache / "sigil/runtime").mkdir(parents=True, mode=0o700)
    (cache / "sigil").chmod(0o777)


def _link(cache: Path) -> None:
    (cache / "sigil").mkdir(parents=True)
    (cache.parent / "elsewhere").mkdir()
    (cache / "sigil/runtime").symlink_to(cache.parent / "elsewhere")


def _file(cache: Path) -> None:
    cache.write_text("")


def _open_to_a_named_user(cache: Path) -> None:
    cache.mkdir(mode=0o700)
    setfacl = shutil.which("setfacl")
    if setfacl is None or subprocess.run([setfacl, "-m", "u:1:rwx", str(cache)], capture_output=True).returncode:
        pytest.skip("requires access control lists")


def _link_through_an_open_folder(cache: Path) -> None:
    (cache.parent / "target").mkdir()
    (cache.parent / "open").mkdir()
    (cache.parent / "open").chmod(0o777)
    (cache.parent / "open/link").symlink_to(cache.parent / "target")
    cache.symlink_to("open/link")


def _read_only(cache: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("the superuser can write to every folder")
    cache.mkdir(mode=0o500)


@pytest.mark.parametrize(
    "prepare",
    [
        _open_to_others,
        _parent_open_to_others,
        _open_to_a_named_user,
        _link,
        _link_through_an_open_folder,
        _file,
        _read_only,
    ],
)
def test_a_cache_that_is_not_safe_or_usable_is_left_alone(tmp_path: Path, runtime_fixture, prepare) -> None:
    runtime, log, _, _ = runtime_fixture
    cache = tmp_path / "cache"
    prepare(cache)
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(7)\n")
    for _ in range(2):
        result = _build(tmp_path / "main.sl", runtime)
        assert (result.returncode, result.stdout) == (0, "8\n"), result.stderr
    assert log.read_text().splitlines() == ["compile"] * 2
    assert not [path for path in cache.rglob("*") if path.is_file()]
    assert not list((tmp_path / "elsewhere").glob("*"))
    assert len(list((tmp_path / "build/.sigil-runtime").glob("*.o"))) == 2


def test_a_link_to_a_private_folder_is_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "real").mkdir(mode=0o700)
    (tmp_path / "links").mkdir()
    (tmp_path / "links/link").symlink_to("../real")
    (tmp_path / "cache").symlink_to(tmp_path / "links/link")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    assert user_runtime_folder() == (tmp_path / "real/sigil/runtime").resolve()


def test_new_parents_of_the_cache_are_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "new/cache"))
    old = os.umask(0)
    try:
        folder = user_runtime_folder()
    finally:
        os.umask(old)
    assert folder == (tmp_path / "new/cache/sigil/runtime").resolve() == user_runtime_folder()
    for path in ("new", "new/cache", "new/cache/sigil", "new/cache/sigil/runtime"):
        assert (tmp_path / path).stat().st_mode & 0o777 == 0o700


def test_a_parent_that_appears_open_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another user can create a folder after the first check, such as below `/tmp`."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "new/cache"))
    mkdir = Path.mkdir

    def late(path: Path, *args, **options) -> None:
        if not (tmp_path / "new").exists():
            mkdir(tmp_path / "new")
            (tmp_path / "new").chmod(0o777)
        mkdir(path, *args, **options)

    monkeypatch.setattr(Path, "mkdir", late)
    assert user_runtime_folder() is None


def _old_objects(tmp_path: Path, runtime: Path) -> tuple[Path, list[str]]:
    """The cache after a build that no other one followed for a month, and the sources of that build."""
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(7)\n")
    inputs = [str(runtime / name) for name in ("a.c", "b.c")]
    cache = tmp_path / "cache/sigil/runtime"
    assert _build(tmp_path / "main.sl", runtime).returncode == 0
    for path in cache.iterdir():
        os.utime(path, (0, 0))
    return cache, inputs


def test_a_cleanup_does_not_take_the_objects_of_another_build(
    tmp_path: Path, runtime_fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, inputs = _old_objects(tmp_path, runtime_fixture[0])
    find = runtime_build._missing
    drops = iter([runtime_build._drop_unused])

    def missing(*arguments) -> list[int]:
        found = find(*arguments)
        for drop in drops:  # Another build that compiled something does it now, and only once.
            drop(cache)
        return found

    monkeypatch.setattr(runtime_build, "_missing", missing)
    objects = runtime_build.cached_runtime_inputs(inputs, tmp_path, c_compiler(), run_command)
    assert len(objects) == 2 and all(Path(path).is_file() for path in objects)


def test_a_cleanup_does_not_take_the_old_objects_of_its_own_build(tmp_path: Path, runtime_fixture) -> None:
    runtime = runtime_fixture[0]
    _old_objects(tmp_path, runtime)
    (runtime / "a.c").write_text("int helper(void) { return 1; }\n")
    result = _build(tmp_path / "main.sl", runtime)
    assert (result.returncode, result.stdout) == (0, "9\n"), result.stderr


def test_the_cache_drops_what_no_build_used_for_a_month(tmp_path: Path, runtime_fixture) -> None:
    runtime, *_ = runtime_fixture
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    print(7)\n")
    assert _build(tmp_path / "main.sl", runtime).returncode == 0
    cache = tmp_path / "cache/sigil/runtime"
    assert cache.stat().st_mode & 0o777 == 0o700
    [old] = cache.glob("*-a.o")
    os.utime(old, (0, 0))
    assert _build(tmp_path / "main.sl", runtime).returncode == 0
    assert old.stat().st_mtime > 0  # A build renews what it uses.
    os.utime(old, (0, 0))
    (cache / ".new-stopped").mkdir()
    os.utime(cache / ".new-stopped", (0, 0))
    (runtime / "a.c").write_text("int helper(void) { return 1; }\n")
    result = _build(tmp_path / "main.sl", runtime)
    assert (result.returncode, result.stdout) == (0, "9\n"), result.stderr
    assert not old.exists() and not (cache / ".new-stopped").exists()
    assert len(list(cache.glob("*.o"))) == 2
