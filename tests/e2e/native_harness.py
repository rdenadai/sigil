from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from textwrap import dedent

import pytest

from conftest import SESSION_RUNTIME_ENV
from src.cli.toolchain import libuv_flags, openssl_flags, sqlite_flags
from src.comptime.runner import Runner
from src.runtime_sources import (
    ASYNC_RUNTIME_SOURCES,
    DIGEST_SOURCES,
    ENV_RUNTIME_SOURCES,
    EVENT_LOOP_SOURCES,
    FILE_RUNTIME_SOURCES,
    GENERATOR_RUNTIME_SOURCES,
    GZIP_SOURCES,
    OPTIMIZED_RUNTIME,
    MATRIX_RUNTIME_SOURCES,
    RUNTIME_SOURCES,
    PASSWORD_SOURCES,
    PROPERTY_RUNTIME_SOURCES,
    REGEX_RUNTIME_SOURCES,
    SHARED_MEMORY_SOURCES,
    SQLITE_SOURCES,
    TLS_RUNTIME_SOURCES,
    WORKER_RUNTIME_SOURCES,
    async_runtime_inputs,
    digest_runtime_inputs,
    env_runtime_inputs,
    event_loop_inputs,
    file_runtime_inputs,
    generator_runtime_inputs,
    gzip_runtime_inputs,
    matrix_runtime_inputs,
    runtime_inputs,
    password_runtime_inputs,
    property_runtime_inputs,
    regex_runtime_inputs,
    shared_memory_inputs,
    sqlite_runtime_inputs,
    tls_runtime_inputs,
    worker_runtime_inputs,
)
from tests.e2e.prebuilt_compiler import COMPTIME_RUNTIME

# Async Tasks and generators share the fiber runtime: build and link each source once.
NATIVE_RUNTIME_SOURCES = tuple(
    dict.fromkeys(
        (
            *RUNTIME_SOURCES,
            *FILE_RUNTIME_SOURCES,
            *ENV_RUNTIME_SOURCES,
            *SHARED_MEMORY_SOURCES,
            *MATRIX_RUNTIME_SOURCES,
            *PROPERTY_RUNTIME_SOURCES,
            *REGEX_RUNTIME_SOURCES,
            *DIGEST_SOURCES,
            *GENERATOR_RUNTIME_SOURCES,
        )
    )
)
# The Task executor objects an async program adds to them.
TASK_RUNTIME_SOURCES = tuple(source for source in ASYNC_RUNTIME_SOURCES if source not in NATIVE_RUNTIME_SOURCES)


ROOT = Path(__file__).parents[2]


E2E_SKIP = pytest.mark.skipif(
    shutil.which("llc") is None or shutil.which("cc") is None,
    reason="native compiler toolchain is required",
)


ASAN_LOG_ENV = "SIGIL_ASAN_LOG"
TSAN_FLAGS = ("-fsanitize=thread", "-pthread")
# A folder that keeps the instrumented programs between test runs. CI leaves it unset and builds all of them.
ASAN_CACHE_ENV = "SIGIL_ASAN_CACHE"
# UndefinedBehaviorSanitizer checks the C runtime in the same programs. GCC leaves the conversion of a float that does not
# fit out of `undefined`.
UBSAN_FLAGS = (
    "-fsanitize=undefined,float-cast-overflow",
    "-fno-sanitize-recover=all",
    "-include",
    str(Path(__file__).with_name("ubsan_options.h")),
)
ASAN_FLAGS = ("-fsanitize=address", *UBSAN_FLAGS, "-fno-omit-frame-pointer")
# A sanitizer finding exits 99, so a test that expects status 1 still sees it.
# Only for a program or tool that hangs. A busy machine made the same program take 27 s instead of 5 s.
HANG_SECONDS = 180
ASAN_OPTIONS = "detect_leaks=1:halt_on_error=1:exitcode=99"


def _record_asan_run() -> None:
    """Record that a test executed a sanitized program.

    The CI gate reads this log to prove that the AddressSanitizer partition
    ran instead of being skipped or left uncollected.
    """
    path = os.environ.get(ASAN_LOG_ENV)
    if not path:
        return
    node_id = os.environ.get("PYTEST_CURRENT_TEST", "").removesuffix(" (call)")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{node_id}\n")


@contextmanager
def _once(directory: Path, name: str) -> Iterator[bool]:
    """Hold a lock, and tell whether this is the first test process that does the work of this name."""
    done = directory / f"{name}.done"
    with open(directory / f"{name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield not done.exists()
        done.touch()


def _compile_once(directory: Path, name: str, command: list[str], sources: list[str]) -> None:
    """Compile C sources into a folder, unless another worker of this test session already did."""
    directory.mkdir(parents=True, exist_ok=True)
    with _once(directory, name) as is_first:
        if not is_first:
            return
        # The other workers wait for these objects, so a few compilers can run at the same time.
        with ThreadPoolExecutor(3) as jobs:
            compiled = jobs.map(
                lambda source: subprocess.run(
                    [*command, "-c", source], cwd=directory, check=True, timeout=HANG_SECONDS
                ),
                sources,
            )
            list(compiled)


@lru_cache
def _runtime_objects(*flags: str) -> Path:
    """Compile the C runtime once per test session.

    Nothing is kept between sessions, so an object never outlives its source.
    """
    directory = Path(os.environ[SESSION_RUNTIME_ENV], sha256(repr(flags).encode()).hexdigest()[:16])
    # Generators and async programs also link fiber objects; they keep their base names.
    inputs = [
        *runtime_inputs(),
        *file_runtime_inputs(),
        *env_runtime_inputs(),
        *shared_memory_inputs(),
        *matrix_runtime_inputs(),
        *property_runtime_inputs(),
        *regex_runtime_inputs(),
        *digest_runtime_inputs(),
        *generator_runtime_inputs(),
        *async_runtime_inputs(),
    ]
    _compile_once(directory, "runtime", ["cc", *flags], list(dict.fromkeys(inputs)))
    return directory


@lru_cache(maxsize=1)
def pkg_config_libuv() -> tuple[str, ...] | None:
    """Compiler and linker flags for libuv from pkg-config, or None when it is unavailable."""
    if shutil.which("pkg-config") is None:
        return None
    found = subprocess.run(["pkg-config", "--cflags", "--libs", "libuv"], capture_output=True, text=True, check=False)
    return tuple(found.stdout.split()) if found.returncode == 0 else None


def require_libuv() -> None:
    if pkg_config_libuv() is None:
        pytest.skip("libuv is not available through pkg-config")


@lru_cache
def _event_loop_objects(*flags: str) -> list[str]:
    """Compile the libuv wait backend next to the runtime objects, only for a program that runs a root Task."""
    require_libuv()
    directory = _runtime_objects(*flags)
    cflags, _ = libuv_flags("cc")
    _compile_once(directory, "event-loop", ["cc", *flags, *cflags], list(event_loop_inputs()))
    return [str((directory / Path(source).name).with_suffix(".o")) for source in EVENT_LOOP_SOURCES]


@lru_cache
def _tls_objects(*flags: str) -> list[str]:
    """Compile TLS next to the runtime objects, only for a program that can ask for it."""
    directory = _runtime_objects(*flags)
    cflags, openssl = openssl_flags()
    _compile_once(directory, "tls", ["cc", *flags, *libuv_flags("cc")[0], *cflags], list(tls_runtime_inputs()))
    return [*(str((directory / Path(source).name).with_suffix(".o")) for source in TLS_RUNTIME_SOURCES), *openssl.args]


@lru_cache
def _worker_objects(*flags: str) -> list[str]:
    """Compile the threads of std.concurrent.worker next to the runtime objects, only for a program that has them."""
    directory = _runtime_objects(*flags)
    cflags, _ = libuv_flags("cc")
    _compile_once(directory, "workers", ["cc", *flags, *cflags], list(worker_runtime_inputs()))
    return ["-pthread", *(str((directory / Path(source).name).with_suffix(".o")) for source in WORKER_RUNTIME_SOURCES)]


@lru_cache
def _gzip_objects(*flags: str) -> list[str]:
    """Compile std.files.gzip and std.files.archive next to the runtime objects, only for a program that uses it."""
    directory = _runtime_objects(*flags)
    _compile_once(directory, "gzip", ["cc", *flags], list(gzip_runtime_inputs()))
    return [*(str((directory / Path(source).name).with_suffix(".o")) for source in GZIP_SOURCES), "-lz", "-ldl"]


@lru_cache
def _password_objects(*flags: str) -> list[str]:
    """Compile the passwords of std.files.digest next to the runtime objects, only for a program that has them."""
    directory = _runtime_objects(*flags)
    cflags, openssl = openssl_flags()
    _compile_once(directory, "passwords", ["cc", *flags, *cflags], list(password_runtime_inputs()))
    return [*(str((directory / Path(source).name).with_suffix(".o")) for source in PASSWORD_SOURCES), *openssl.args]


def _sqlite_objects(*flags: str) -> list[str]:
    """Compile the natives of std.data.sqlite next to the runtime objects, only for a program that has them."""
    directory = _runtime_objects(*flags)
    cflags, sqlite = sqlite_flags("cc")
    _compile_once(directory, "sqlite", ["cc", *flags, *cflags, *libuv_flags("cc")[0]], list(sqlite_runtime_inputs()))
    objects = [str((directory / Path(source).name).with_suffix(".o")) for source in SQLITE_SOURCES]
    return [*objects, *sqlite.args, *(f"-l{library}" for library in sqlite.libs)]


def _async_link_inputs(program: Path, *flags: str) -> list[str]:
    """The Task runtime objects when the program uses async code, plus libuv when it runs a root Task or uses std.files.io,
    std.network.net or std.data.sqlite.

    A root Task comes from `async main` or an async test. These are the programs `sigilc` links with libuv.
    """
    ir_text = program.read_text()
    uses_workers = "@sigil_worker_" in ir_text
    natives = ("io", "net", "listener", "stream", "process", "http", "sqlite", "tls")
    uses_io = uses_workers or any(f"@sigil_{name}_" in ir_text for name in natives)
    if "@sigil_task_" not in ir_text and not uses_io:
        return []
    runtime = _runtime_objects(*flags)
    objects = [str((runtime / Path(source).name).with_suffix(".o")) for source in TASK_RUNTIME_SOURCES]
    if "@sigil_task_run_main" not in ir_text and not uses_io:
        return objects
    _, libuv = libuv_flags("cc")
    return [
        *objects,
        *_event_loop_objects(*flags),
        *(_worker_objects(*flags) if uses_workers else ()),
        *(_sqlite_objects(*flags) if "@sigil_sqlite_" in ir_text else ()),
        *(_tls_objects(*flags) if "@sigil_tls_" in ir_text else ()),
        *libuv.args,
        *(f"-L{folder}" for folder in libuv.search),
        *(f"-l{library}" for library in libuv.libs),
    ]


def _can_evaluate(program: Path) -> bool:
    """Whether the compiler runs code of this program: a `comptime` expression, or the condition of a refinement type,
    which std.chrono.date has too."""
    texts = [path.read_text() for path in program.parent.glob("*.sl") if path.is_file()]
    return any("comptime" in text or " where " in text or "std.chrono.date" in text for text in texts)


@lru_cache
def _add_comptime_runtime(objects: Path) -> None:
    """Put the library that evaluates `comptime` expressions next to the runtime objects, where the compiler looks."""
    with _once(objects, "comptime") as is_first:
        if is_first:
            library = Runner(objects, check=False).runtime(full=True)
            assert library is not None
            library.replace(objects / COMPTIME_RUNTIME)


@lru_cache(maxsize=1)
def _compiler() -> subprocess.Popen[str]:
    """Start the compiler that this test process uses. It stops when its input closes."""
    return subprocess.Popen(
        [sys.executable, "-m", "tests.e2e.prebuilt_compiler"],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def compile_program(
    program: Path, build_dir: Path, *options: str, input_data: str = "", limits: tuple[float, float] | None = None
) -> subprocess.CompletedProcess[str]:
    """Compile a Sigil file in its own process, linking the shared runtime objects.

    `limits` replaces the seconds that a case of a property test, and an attempt to shrink it, may take.
    """
    arguments = [str(program), "--build-dir", str(build_dir), *options]
    with tempfile.TemporaryDirectory(prefix="sigil-compile-") as directory:
        streams = [Path(directory, name) for name in ("stdin", "stdout", "stderr")]
        for stream, text in zip(streams, (input_data, "", ""), strict=True):
            stream.write_text(text)
        compiler = _compiler()
        assert compiler.stdin is not None and compiler.stdout is not None
        # `--optimize` also optimizes the runtime, so these programs test it.
        objects = _runtime_objects(*(OPTIMIZED_RUNTIME if "--optimize" in options else ()))
        if "--optimize" in options or _can_evaluate(program):
            _add_comptime_runtime(objects)
        print(json.dumps([str(objects), limits, arguments, *map(str, streams)]), file=compiler.stdin, flush=True)
        status = int(compiler.stdout.readline())
        result = subprocess.CompletedProcess(arguments, status, streams[1].read_text(), streams[2].read_text())
    # The compiler builds the libuv backend itself, only for a program that runs a root Task.
    if status != 0 and ("uv.h" in result.stderr or "-luv" in result.stderr):
        require_libuv()
    if status != 0 and "std.files.gzip and std.files.archive need" in result.stderr:
        pytest.skip("the zlib library is not installed")
    if status != 0 and "std.data.sqlite needs" in result.stderr:
        pytest.skip("the SQLite library is not installed")
    return result


def run_program(
    tmp_path: Path,
    source: str,
    *,
    capture_native_output: bool = False,
    input_data: str | None = None,
    optimize: bool = False,
) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text(dedent(source))
    options = ("--optimize",) if optimize else ()
    if not capture_native_output:
        options += ("--run",)
    result = compile_program(program, build_dir, *options, input_data=input_data or "")
    if capture_native_output and result.returncode == 0:
        return subprocess.run(
            [str(build_dir / "program")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            input=input_data if input_data is not None else "",
            check=False,
            timeout=HANG_SECONDS,
        )
    return result


@lru_cache(maxsize=1)
def _asan_is_available() -> bool:
    """Whether the runtimes of AddressSanitizer and of UndefinedBehaviorSanitizer are there."""
    for library in ("libasan.so", "libubsan.so"):
        found = subprocess.run(["cc", f"-print-file-name={library}"], capture_output=True, text=True, check=True)
        if not Path(found.stdout.strip()).is_file():
            return False
    return True


@lru_cache(maxsize=1)
def _asan_pipeline() -> str:
    version = subprocess.run(
        ["opt", "--version"], capture_output=True, text=True, check=True, timeout=HANG_SECONDS
    ).stdout
    match = re.search(r"LLVM version (\d+)", version)
    if match is None:
        raise RuntimeError("Could not determine LLVM opt version")
    return "asan-pipeline" if int(match.group(1)) <= 15 else "asan"


def instrument_asan_ir(source: Path, tmp_path: Path) -> Path:
    return _instrument_ir(source, tmp_path, "sanitize_address", _asan_pipeline())


def _instrument_ir(source: Path, tmp_path: Path, attribute: str, passes: str) -> Path:
    instrument_input = tmp_path / "effect-asan-input.ll"
    instrumented_ir = tmp_path / "effect-asan.ll"
    instrumented_object = tmp_path / "effect-asan.o"
    llvm_ir = source.read_text()
    instrument_input.write_text(re.sub(r"^(define .*) \{$", rf"\1 {attribute} {{", llvm_ir, flags=re.MULTILINE))
    instrumented = subprocess.run(
        ["opt", f"-passes={passes}", "-S", str(instrument_input), "-o", str(instrumented_ir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=HANG_SECONDS,
    )
    assert instrumented.returncode == 0, instrumented.stderr
    compiled = subprocess.run(
        ["llc", "-O0", str(instrumented_ir), "-filetype=obj", "-o", str(instrumented_object)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=HANG_SECONDS,
    )
    assert compiled.returncode == 0, compiled.stderr
    return instrumented_object


def require_asan() -> None:
    if sys.platform != "linux":
        pytest.skip("AddressSanitizer link flags are Linux-specific")
    if not _asan_is_available():
        pytest.skip("The runtime of AddressSanitizer or UndefinedBehaviorSanitizer is unavailable")
    if shutil.which("opt") is None:
        pytest.skip("LLVM opt is required for AddressSanitizer instrumentation")


@lru_cache(maxsize=1)
def _asan_toolchain_key() -> bytes:
    """Digest of all that decides an instrumented program, except its IR: this build, the C runtime and the tools."""
    digest = sha256(Path(__file__).read_bytes() + Path(__file__).with_name("ubsan_options.h").read_bytes())
    runtime = ROOT / "src/runtime"
    for path in sorted(path for path in runtime.rglob("*") if path.suffix in {".c", ".h"}):
        digest.update(f"{path.relative_to(runtime)}\0".encode() + sha256(path.read_bytes()).digest())
    for tool in ("cc", "opt", "llc"):
        version = subprocess.run([tool, "--version"], capture_output=True, check=True, timeout=HANG_SECONDS).stdout
        digest.update(str(shutil.which(tool)).encode() + version)
    digest.update(repr((NATIVE_RUNTIME_SOURCES, TASK_RUNTIME_SOURCES, pkg_config_libuv())).encode())
    return digest.digest()


def asan_binary(tmp_path: Path, program_ll: Path) -> Path:
    """Build a program with AddressSanitizer, or take the same build of an earlier run. The caller always runs it."""
    folder = os.environ.get(ASAN_CACHE_ENV)
    if not folder:
        return _build_asan_binary(tmp_path, program_ll)
    cached = Path(folder) / sha256(_asan_toolchain_key() + program_ll.read_bytes()).hexdigest()
    output = tmp_path / "effect-asan"
    if cached.is_file():
        shutil.copy2(cached, output)
        return output
    _build_asan_binary(tmp_path, program_ll)
    cached.parent.mkdir(parents=True, exist_ok=True)
    staged = cached.with_name(f"{cached.name}.{os.getpid()}")
    shutil.copy2(output, staged)
    staged.replace(cached)
    return output


def _build_asan_binary(tmp_path: Path, program_ll: Path) -> Path:
    """Instrument compiled IR with AddressSanitizer and link it with the runtime objects."""
    return _link_instrumented(
        tmp_path / "effect-asan", program_ll, instrument_asan_ir(program_ll, tmp_path), ASAN_FLAGS
    )


def tsan_binary(tmp_path: Path, program_ll: Path) -> Path:
    """Instrument compiled IR with ThreadSanitizer and link it with the runtime objects."""
    instrumented_object = _instrument_ir(program_ll, tmp_path, "sanitize_thread", "tsan-module,function(tsan)")
    return _link_instrumented(tmp_path / "effect-tsan", program_ll, instrumented_object, TSAN_FLAGS)


def _link_instrumented(output: Path, program_ll: Path, instrumented_object: Path, flags: tuple[str, ...]) -> Path:
    runtime = _runtime_objects(*flags)
    linked = subprocess.run(
        [
            "cc",
            *flags,
            str(instrumented_object),
            *(str((runtime / Path(source).name).with_suffix(".o")) for source in NATIVE_RUNTIME_SOURCES),
            *_async_link_inputs(program_ll, *flags),
            *(
                _gzip_objects(*flags)
                if any(name in program_ll.read_text() for name in ("@sigil_gzip_", "@sigil_archive_"))
                else ()
            ),
            *(_password_objects(*flags) if "@sigil_password_" in program_ll.read_text() else ()),
            "-no-pie",
            "-lm",
            "-o",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=HANG_SECONDS,
    )
    assert linked.returncode == 0, linked.stderr
    return output


def binaries(tmp_path: Path, source: str) -> list[Path]:
    """Build a program as `sigilc` does, and again under AddressSanitizer."""
    require_asan()
    program = tmp_path / "program.sl"
    program.write_text(source)
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 0, result.stderr
    return [tmp_path / "build/program", asan_binary(tmp_path, tmp_path / "build/program.ll")]


def run_with_asan(
    tmp_path: Path,
    source: str,
    expected: str,
    *,
    input_data: str | None = None,
    exit_code: int = 0,
    optimize: bool = False,
) -> None:
    """Run a program natively, then instrumented with ASan; `optimize` instruments the -O3 IR."""
    require_asan()
    result = run_program(tmp_path, source, capture_native_output=True, input_data=input_data, optimize=optimize)
    assert (tmp_path / "build/program.o").is_file(), result.stderr
    assert result.returncode == exit_code, result.stderr
    assert result.stdout == expected, (result.stdout, expected)

    program_ll = tmp_path / "build" / ("program_opt.ll" if optimize else "program.ll")
    checked = run_asan_binary(asan_binary(tmp_path, program_ll), input_data=input_data)
    assert checked.returncode == exit_code, checked.stderr
    assert checked.stdout == expected, (checked.stdout, expected)


def run_asan_binary(
    binary: Path,
    *arguments: str | bytes,
    input_data: str | None = None,
    cwd: Path = ROOT,
    env: dict[str, str | bytes] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run an instrumented binary in `env`, or else in this environment; fail on any sanitizer report, whatever the
    program's own exit status."""
    checked = subprocess.run(
        [str(binary), *arguments],
        cwd=cwd,
        env={**(os.environ if env is None else env), "ASAN_OPTIONS": ASAN_OPTIONS},
        input=input_data if input_data is not None else "",
        capture_output=True,
        text=True,
        check=False,
        timeout=HANG_SECONDS,
    )
    assert checked.returncode != 99 and "Sanitizer" not in checked.stderr, checked.stderr
    _record_asan_run()
    return checked


def run_asan(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)


def run_limited(binary: Path, limit: int, value: int) -> subprocess.CompletedProcess[str]:
    """Run a program with a lower limit of the system."""
    command = [sys.executable, "-c", _LIMITED, str(limit), str(value), str(binary)]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=60)


_LIMITED = """import os, resource, sys
limit, value, binary = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
resource.setrlimit(limit, (value, resource.getrlimit(limit)[1]))
os.execv(binary, [binary])
"""
