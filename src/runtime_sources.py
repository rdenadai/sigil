"""The C runtime: which sources a program needs, by the natives that its LLVM IR declares."""

from __future__ import annotations

import re
from pathlib import Path

from src.parser.schema import ASTType

# C runtime files linked into every program
RUNTIME_SOURCES = (
    "ownership.c",
    "stack.c",
    "contracts.c",
    "enums.c",
    "junctions.c",
    "effects.c",
    "arrays.c",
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
    "std/io.c",
    "std/net.c",
    "std/listener.c",
    "std/streams/streams.c",
    "std/streams/reads.c",
    "std/streams/writes.c",
    "std/streams/secure.c",
    "std/process.c",
    "std/stop.c",
    "std/http.c",
)
EVENT_LOOP_SYMBOLS = re.compile(
    r"^declare [^\n]*@sigil_(?:io|net|listener|stream|process|http|sqlite|tls)_", re.MULTILINE
)

# TLS over OpenSSL, linked only into programs that can ask for it.
TLS_RUNTIME_SOURCES = ("std/tls.c",)
TLS_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_tls_", re.MULTILINE)

# The natives that take the signals of the process, or end it. They need a program of their own.
SERVICE_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_process_(wait_for_stop|finish_within)\"?\(", re.MULTILINE)

# The natives of std.fs and of the files and buffers of std.io, linked only into programs that import one of them.
FILE_RUNTIME_SOURCES = ("std/fs.c", "std/files.c")
FILE_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:fs|file)_", re.MULTILINE)

# The natives of std.gzip and std.archive, linked with the zlib of the system only into programs that use one of
# them.
GZIP_SOURCES = ("std/gzip.c", "std/archive.c")
GZIP_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:gzip|archive)_", re.MULTILINE)

# The natives of std.env, std.time, std.random and std.uuid that ask the system, linked only into programs that use one.
ENV_RUNTIME_SOURCES = ("std/env.c", "std/clock.c", "std/entropy.c")
ENV_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:env|clock|entropy)_", re.MULTILINE)

# The natives of std.shared, linked only into programs that import it.
SHARED_MEMORY_SOURCES = ("std/shared.c",)
SHARED_MEMORY_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_shared_", re.MULTILINE)

# The natives of std.sqlite, linked with the SQLite of the system only into programs that import it. An async one waits,
# so they come with the event loop.
SQLITE_SOURCES = ("std/sqlite/sqlite.c", "std/sqlite/perform.c", "std/sqlite/later.c")
SQLITE_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_sqlite_", re.MULTILINE)

# The threads of std.worker, linked only into programs that import it.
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
    "matrix/from_values.c",
    "matrix/to_values.c",
    "matrix/render.c",
)
MATRIX_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_matrix_", re.MULTILINE)

# The patterns of std.regex and their search, linked only into programs that import it.
REGEX_RUNTIME_SOURCES = ("regex/classes.c", "regex/parse.c", "regex/search.c")
REGEX_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_regex_", re.MULTILINE)

# The cases, generators and choices of property tests, linked only into test binaries that have one.
PROPERTY_RUNTIME_SOURCES = ("testing/choices.c", "testing/values.c")
PROPERTY_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:property|draw)_", re.MULTILINE)

# C runtime files linked only into programs that define a generator.
GENERATOR_RUNTIME_SOURCES = (*FIBER_RUNTIME_SOURCES, "fiber/generator.c")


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
    """Return the C sources of std.fs; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in FILE_RUNTIME_SOURCES]


def env_runtime_inputs() -> list[str]:
    """Return the C sources of std.env, std.time and std.random; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in ENV_RUNTIME_SOURCES]


def gzip_runtime_inputs() -> list[str]:
    """Return the C sources of std.gzip and std.archive; tests can supply a prebuilt object instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in GZIP_SOURCES]


def shared_memory_inputs() -> list[str]:
    """Return the C sources of std.shared; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in SHARED_MEMORY_SOURCES]


def sqlite_runtime_inputs() -> list[str]:
    """Return the C sources of std.sqlite; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in SQLITE_SOURCES]


def worker_runtime_inputs() -> list[str]:
    """Return the C sources of std.worker; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in WORKER_RUNTIME_SOURCES]


def matrix_runtime_inputs() -> list[str]:
    """Return the C sources of Matrix; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in MATRIX_RUNTIME_SOURCES]


def regex_runtime_inputs() -> list[str]:
    """Return the C sources of std.regex; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in REGEX_RUNTIME_SOURCES]


def property_runtime_inputs() -> list[str]:
    """Return the C sources of property tests; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in PROPERTY_RUNTIME_SOURCES]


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
) -> dict[str, bool]:
    """The runtime arguments of `link_program` for an analyzed graph and its linked LLVM IR."""
    # A native that waits creates Tasks even when no Sigil code uses async syntax.
    workers = WORKER_SYMBOLS.search(llvm_ir) is not None
    waits = workers or EVENT_LOOP_SYMBOLS.search(llvm_ir) is not None
    uses_async = waits or ASYNC_RUNTIME_SYMBOLS.search(llvm_ir) is not None
    return {
        "async_runtime": uses_async,
        "event_loop": waits or (uses_async and _runs_root_task(analyses, root_name, test_mode=test_mode)),
        "tls": TLS_SYMBOLS.search(llvm_ir) is not None,
        "files": FILE_SYMBOLS.search(llvm_ir) is not None,
        "environment": ENV_SYMBOLS.search(llvm_ir) is not None,
        "gzip": GZIP_SYMBOLS.search(llvm_ir) is not None,
        "shared_memory": SHARED_MEMORY_SYMBOLS.search(llvm_ir) is not None,
        "sqlite": SQLITE_SYMBOLS.search(llvm_ir) is not None,
        "workers": workers,
        "matrices": MATRIX_SYMBOLS.search(llvm_ir) is not None,
        "patterns": REGEX_SYMBOLS.search(llvm_ir) is not None,
        "properties": PROPERTY_SYMBOLS.search(llvm_ir) is not None,
        "generators": any(module.get("uses_generators") for module in analyses.values()),
        "optimize": optimize,
    }


def generator_runtime_inputs() -> list[str]:
    """Return the C sources of the generator runtime; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in GENERATOR_RUNTIME_SOURCES]
