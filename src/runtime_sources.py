"""The C runtime: which sources a program needs, by the natives that its LLVM IR declares."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from src.cli.toolchain import LinkOptions, is_msvc, libuv_flags, openssl_flags, sqlite_flags
from src.parser.schema import ASTType

# The runtime reads one block of memory as several types, and an overflow of its counters must not be undefined.
OPTIMIZED_RUNTIME = ("-O2", "-fno-strict-aliasing", "-fwrapv")

# C runtime files linked into every program
RUNTIME_SOURCES = (
    "ownership.c",
    "weak.c",
    "stack.c",
    "contracts.c",
    "enums.c",
    "junctions.c",
    "effects.c",
    "arrays.c",
    "hash.c",
    "lists.c",
    "sets.c",
    "tuples.c",
    "maps.c",
    "iterator.c",
    "print.c",
    "text.c",
    "input.c",
    "cast.c",
    "float_digits.c",
    "strings.c",
    "string_methods.c",
    "unicode.c",
    "encoding.c",
    "ffi.c",
)


# The stackful fibers shared by async Tasks and generators.
FIBER_RUNTIME_SOURCES = ("fiber/fiber.c",)

# C runtime files linked only into programs that use async code.
# They live in subfolders, so ordinary programs and the top-level source list never see them.
ASYNC_RUNTIME_SOURCES = (
    *FIBER_RUNTIME_SOURCES,
    "tasks/executor.c",
)
ASYNC_RUNTIME_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_task_", re.MULTILINE)
# The libuv wait backend and the natives that wait on it, linked with libuv only into programs that run an event
# loop or use such natives.
EVENT_LOOP_SOURCES = (
    "tasks/uv_backend.c",
    "std/files/io.c",
    "std/network/net.c",
    "std/network/listener.c",
    "std/network/streams/streams.c",
    "std/network/streams/reads.c",
    "std/network/streams/writes.c",
    "std/network/streams/secure.c",
    "std/system/process.c",
    "std/system/stop.c",
    "std/network/http.c",
)
EVENT_LOOP_SYMBOLS = re.compile(
    r"^declare [^\n]*@sigil_(?:io|net|listener|stream|process|http|sqlite|tls)_", re.MULTILINE
)

# TLS over OpenSSL, linked only into programs that can ask for it.
TLS_RUNTIME_SOURCES = ("std/network/tls.c",)
TLS_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_tls_", re.MULTILINE)

# The natives that take the signals of the process, or end it. They need a program of their own.
SERVICE_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_process_(wait_for_stop|finish_within)\"?\(", re.MULTILINE)

# The natives of std.files.fs and of the files and buffers of std.files.io, linked only into programs that import one of
# them.
FILE_RUNTIME_SOURCES = ("std/files/fs.c", "std/files/files.c")
FILE_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:fs|file)_", re.MULTILINE)

# The digests of std.files.digest, linked only into programs that use one.
DIGEST_SOURCES = ("std/files/digest.c",)
DIGEST_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_digest_", re.MULTILINE)

# The passwords of std.files.digest, linked with OpenSSL only into programs that use one.
PASSWORD_SOURCES = ("std/files/password.c",)
PASSWORD_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_password_", re.MULTILINE)

# The natives of std.files.gzip and std.files.archive, linked with the zlib of the system only into programs that use
# one of them.
GZIP_SOURCES = ("std/files/gzip.c", "std/files/archive.c")
GZIP_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:gzip|archive)_", re.MULTILINE)

# The natives of std.system.env, std.chrono.time, std.numbers.random, std.formats.uuid and std.system.log that ask the
# system, linked only into programs that use one.
ENV_RUNTIME_SOURCES = ("std/system/env.c", "std/chrono/clock.c", "std/numbers/entropy.c", "std/system/log.c")
ENV_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:env|clock|entropy|log)_", re.MULTILINE)

# The natives of std.system.shared, linked only into programs that import it.
SHARED_MEMORY_SOURCES = ("std/system/shared.c",)
SHARED_MEMORY_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_shared_", re.MULTILINE)

# The natives of std.data.sqlite, linked with the SQLite of the system only into programs that import it. An async one
# waits, so they come with the event loop.
SQLITE_SOURCES = ("std/data/sqlite/sqlite.c", "std/data/sqlite/perform.c", "std/data/sqlite/later.c")
SQLITE_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_sqlite_", re.MULTILINE)

# The threads of std.concurrent.worker, linked only into programs that import it.
WORKER_RUNTIME_SOURCES = ("workers/transfer.c", "workers/port.c", "workers/channel.c", "workers/worker.c")
WORKER_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:worker|sender|receiver)_", re.MULTILINE)

# The storage, kernels and text of Matrix, linked only into programs that use one.
MATRIX_RUNTIME_SOURCES = (
    "matrix/matrix.c",
    "matrix/elementwise.c",
    "matrix/choose.c",
    "matrix/sequence.c",
    "matrix/map.c",
    "matrix/arrange.c",
    "matrix/sort.c",
    "matrix/reduce.c",
    "matrix/product.c",
    "matrix/linalg.c",
    "matrix/from_values.c",
    "matrix/to_values.c",
    "matrix/render.c",
)
MATRIX_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:matrix|linalg)_", re.MULTILINE)

# The patterns of std.formats.regex and their search, linked only into programs that import it.
REGEX_RUNTIME_SOURCES = ("regex/classes.c", "regex/parse.c", "regex/search.c")
REGEX_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_regex_", re.MULTILINE)

# The search of a test for objects that nothing can reach, and `allow_cycles` of std.language.testing.
TEST_OBJECT_SOURCES = ("testing/objects.c", "testing/scopes.c", "testing/coverage.c")
TEST_OBJECT_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_test_", re.MULTILINE)

# The cases, generators and choices of property tests, linked only into test binaries that have one.
PROPERTY_RUNTIME_SOURCES = (*TEST_OBJECT_SOURCES, "testing/choices.c", "testing/row_encoding.c", "testing/values.c")
PROPERTY_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:property|draw)_", re.MULTILINE)

# C runtime files linked only into programs that define a generator.
GENERATOR_RUNTIME_SOURCES = (*FIBER_RUNTIME_SOURCES, "fiber/generator.c")

# The errno of the platform, linked only into programs that read it. The compiler needs it to tell an
# interrupted wait from a real failure, and no program of the language has another use for it.
PLATFORM_RUNTIME_SOURCES = ("platform/errno.c", "platform/llvm_target.c")
PLATFORM_SYMBOLS = re.compile(r"^declare [^\n]*@platform_(?:errno_value|errno_interrupted)", re.MULTILINE)


def runtime_inputs() -> list[str]:
    """Return the C runtime sources; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in RUNTIME_SOURCES]


def async_runtime_inputs() -> list[str]:
    """Return the C sources of the async runtime; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in ASYNC_RUNTIME_SOURCES]


def event_loop_inputs() -> list[str]:
    """Return the C sources of the libuv wait backend; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in EVENT_LOOP_SOURCES]


def tls_runtime_inputs() -> list[str]:
    """Return the C sources of TLS; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in TLS_RUNTIME_SOURCES]


def file_runtime_inputs() -> list[str]:
    """Return the C sources of std.files.fs; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in FILE_RUNTIME_SOURCES]


def env_runtime_inputs() -> list[str]:
    """Return the C sources of std.system.env, std.chrono.time and std.numbers.random, which tests can prebuild."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in ENV_RUNTIME_SOURCES]


def digest_runtime_inputs() -> list[str]:
    """Return the C sources of the digests of std.files.digest; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in DIGEST_SOURCES]


def password_runtime_inputs() -> list[str]:
    """Return the C sources of the passwords of std.files.digest; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in PASSWORD_SOURCES]


def gzip_runtime_inputs() -> list[str]:
    """Return the C sources of std.files.gzip and std.files.archive; tests can supply a prebuilt object instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in GZIP_SOURCES]


def shared_memory_inputs() -> list[str]:
    """Return the C sources of std.system.shared; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in SHARED_MEMORY_SOURCES]


def sqlite_runtime_inputs() -> list[str]:
    """Return the C sources of std.data.sqlite; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in SQLITE_SOURCES]


def worker_runtime_inputs() -> list[str]:
    """Return the C sources of std.concurrent.worker; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in WORKER_RUNTIME_SOURCES]


def matrix_runtime_inputs() -> list[str]:
    """Return the C sources of Matrix; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in MATRIX_RUNTIME_SOURCES]


def regex_runtime_inputs() -> list[str]:
    """Return the C sources of std.formats.regex; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in REGEX_RUNTIME_SOURCES]


def test_object_inputs() -> list[str]:
    """Return the C source of the objects of a test; tests can supply a prebuilt object instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in TEST_OBJECT_SOURCES]


def property_runtime_inputs() -> list[str]:
    """Return the C sources of property tests; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in PROPERTY_RUNTIME_SOURCES]


def generator_runtime_inputs() -> list[str]:
    """Return the C sources of the generator runtime; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in GENERATOR_RUNTIME_SOURCES]


def platform_runtime_inputs() -> list[str]:
    """Return the C sources of the platform helpers; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in PLATFORM_RUNTIME_SOURCES]


@dataclass(frozen=True, slots=True)
class RuntimeParts:
    """The parts of the C runtime that a program links besides the one of every program."""

    async_runtime: bool = False  # The fibers and the executor of Tasks.
    event_loop: bool = False  # What waits: the libuv backend and the natives that use it, with libuv.
    tls: bool = False  # With OpenSSL.
    files: bool = False  # std.files.fs, and the files of std.files.io.
    environment: bool = False  # std.system.env, std.chrono.time, std.numbers.random and std.formats.uuid.
    shared_memory: bool = False
    digests: bool = False  # std.files.digest, but for its passwords.
    passwords: bool = False  # Those of std.files.digest, with OpenSSL.
    gzip: bool = False  # std.files.gzip and std.files.archive, with zlib.
    sqlite: bool = False  # With the SQLite of the system.
    workers: bool = False
    matrices: bool = False
    patterns: bool = False  # std.formats.regex.
    test_objects: bool = False  # Any test, and std.language.testing.
    properties: bool = False  # Tests with parameters.
    generators: bool = False
    platform_helpers: bool = False  # The errno of the platform, for the compiler.
    optimize: bool = False  # Compile the runtime with optimizations.

    def sources(self, compiler: str) -> tuple[list[str], list[str], LinkOptions]:
        """The C runtime inputs, their compile flags, and the libraries they need."""
        inputs = runtime_inputs()
        cflags: list[str] = []
        libraries = LinkOptions()
        if self.async_runtime:
            inputs += async_runtime_inputs()
        if self.event_loop:
            cflags, libraries = libuv_flags(compiler)
            inputs += event_loop_inputs()
        if self.tls or self.passwords:
            openssl_cflags, openssl = openssl_flags()
            cflags, libraries = [*cflags, *openssl_cflags], libraries.extended(openssl)
        if self.tls:
            inputs += tls_runtime_inputs()
        if self.digests:
            inputs += digest_runtime_inputs()
        if self.passwords:
            inputs += password_runtime_inputs()
        # The async natives of std.files.io and the natives of std.system.shared, std.files.gzip and std.files.archive
        # use the errors and the byte lists of files.
        if self.files or self.event_loop or self.shared_memory or self.gzip:
            inputs += file_runtime_inputs()
        if self.environment:
            inputs += env_runtime_inputs()
        if self.shared_memory:
            inputs += shared_memory_inputs()
            if sys.platform.startswith("linux"):
                # glibc before 2.34 has shm_open in a library of its own.
                libraries = libraries.extended(LinkOptions(("rt",)))
        if self.gzip:
            inputs += gzip_runtime_inputs()
            # glibc before 2.34 has dlopen in a library of its own.
            libraries = libraries.extended(LinkOptions(("z", "dl") if sys.platform.startswith("linux") else ("z",)))
        if self.sqlite:
            sqlite_cflags, sqlite_libraries = sqlite_flags(compiler)
            cflags, libraries = [*cflags, *sqlite_cflags], libraries.extended(sqlite_libraries)
            inputs += sqlite_runtime_inputs()
        if self.workers:
            cflags = [*cflags, "-pthread"]
            inputs += worker_runtime_inputs()
        if self.matrices:
            inputs += matrix_runtime_inputs()
        if self.patterns:
            inputs += regex_runtime_inputs()
        if self.test_objects:
            inputs += test_object_inputs()
        if self.properties:
            inputs += property_runtime_inputs()
        # The scopes of a test ask for the fiber that runs.
        if self.generators or self.test_objects or self.properties:
            inputs += generator_runtime_inputs()
        if self.platform_helpers:
            inputs += platform_runtime_inputs()
        if self.optimize and not is_msvc(compiler):
            cflags = [*cflags, *OPTIMIZED_RUNTIME]
        if is_msvc(compiler):
            # The runtime uses the atomics of C11, and the compiler of Windows only takes them when the option that
            # names the standard is there and the one that turns them on.
            cflags = [*cflags, "/std:c11", "/experimental:c11atomics"]
        # Async Tasks and generators share the fiber runtime: link each source once.
        return list(dict.fromkeys(inputs)), cflags, libraries


def _runs_root_task(analyses: dict, root_name: str, *, test_mode: bool) -> bool:
    """Whether the program runs an event loop of its own: it has `async main` or runs async tests."""
    for node in analyses[root_name]["body"]:
        if node.type == ASTType.MAIN_DECLARATION and node.value.is_async:
            return True
        if test_mode and node.type == ASTType.TEST_DECLARATION and node.children[0].value.is_async:
            return True
    return False


def runtime_link_options(
    analyses: dict, root_name: str, llvm_ir: str, *, test_mode: bool = False, optimize: bool = False
) -> RuntimeParts:
    """The parts to link for an analyzed graph and its linked LLVM IR."""
    # Every pattern below is about a declaration, and the bodies are most of the text.
    llvm_ir = "\n".join(line for line in llvm_ir.splitlines() if line.startswith("declare "))
    # A native that waits creates Tasks even when no Sigil code uses async syntax.
    workers = WORKER_SYMBOLS.search(llvm_ir) is not None
    waits = workers or EVENT_LOOP_SYMBOLS.search(llvm_ir) is not None
    uses_async = waits or ASYNC_RUNTIME_SYMBOLS.search(llvm_ir) is not None
    return RuntimeParts(
        async_runtime=uses_async,
        event_loop=waits or (uses_async and _runs_root_task(analyses, root_name, test_mode=test_mode)),
        tls=TLS_SYMBOLS.search(llvm_ir) is not None,
        files=FILE_SYMBOLS.search(llvm_ir) is not None,
        environment=ENV_SYMBOLS.search(llvm_ir) is not None,
        digests=DIGEST_SYMBOLS.search(llvm_ir) is not None,
        passwords=PASSWORD_SYMBOLS.search(llvm_ir) is not None,
        gzip=GZIP_SYMBOLS.search(llvm_ir) is not None,
        shared_memory=SHARED_MEMORY_SYMBOLS.search(llvm_ir) is not None,
        sqlite=SQLITE_SYMBOLS.search(llvm_ir) is not None,
        workers=workers,
        matrices=MATRIX_SYMBOLS.search(llvm_ir) is not None,
        patterns=REGEX_SYMBOLS.search(llvm_ir) is not None,
        test_objects=TEST_OBJECT_SYMBOLS.search(llvm_ir) is not None,
        properties=PROPERTY_SYMBOLS.search(llvm_ir) is not None,
        generators=any(module.get("uses_generators") for module in analyses.values()),
        platform_helpers=PLATFORM_SYMBOLS.search(llvm_ir) is not None,
        optimize=optimize,
    )
