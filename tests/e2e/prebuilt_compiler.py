"""Compile Sigil programs for the native tests with prebuilt runtime objects.

Run as ``python -m tests.e2e.prebuilt_compiler``. Each input line is a JSON list
with the folder of the runtime objects, the limits for a property test, the
compiler arguments, and the files for stdin, stdout and stderr. The answer is the
exit status of the compiler.

Starting Python and compiling the C runtime took most of the time of a native
test. This process does both once, and forks for each program, so a compilation
never sees the state of another one. ``test_example_programs.py`` covers the
shipped compiler and its own runtime builds.
"""

import gc
import json
import os
import signal
import subprocess
import sys
import traceback
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

# The compiler imports these on demand, which would repeat in each fork.
import src.codegen
import src.comptime.evaluate
import src.runtime_build  # noqa: F401
from src import main, runtime_sources, test_runner
from src.analyzer.core_protocols import core_declarations
from src.build_cache import compiler_states
from src.comptime.runner import Runner
from src.properties import process, runner

COMPILE_TIMEOUT = 180
# A property test starts hundreds of processes, which takes several times longer on a busy machine.
PROPERTY_TIMEOUT = 240
COMPTIME_RUNTIME = "comptime-runtime.so"
# The runtime objects again. A linker copies all of an object, but only the needed members of an archive.
RUNTIME_ARCHIVE = "runtime.a"


def compile_in_child(arguments: list[str], *streams: str) -> None:
    signal.alarm(PROPERTY_TIMEOUT if "--test" in arguments else COMPILE_TIMEOUT)
    for descriptor, path in enumerate(streams):
        os.dup2(os.open(path, os.O_RDONLY if descriptor == 0 else os.O_WRONLY), descriptor)
    sys.argv[1:] = arguments
    try:
        status = main.main()
    except SystemExit as stopped:
        status = stopped.code
    except BaseException:
        traceback.print_exc()
        status = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status & 0xFF)


@cache
def archive_members(archive: Path) -> frozenset[str]:
    """The paths of the objects that the harness put in the archive next to them."""
    listed = subprocess.run(["ar", "t", archive], capture_output=True, text=True, check=True).stdout
    return frozenset(str(archive.with_name(name)) for name in listed.split())


def use_objects(objects: Path) -> None:
    """Link the objects of this folder instead of compiling the runtime."""
    runtime_sources.runtime_inputs = lambda: [
        str((objects / source).with_suffix(".o")) for source in runtime_sources.RUNTIME_SOURCES
    ]
    runtime_sources.file_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.FILE_RUNTIME_SOURCES
    ]
    runtime_sources.env_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.ENV_RUNTIME_SOURCES
    ]
    runtime_sources.test_object_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.TEST_OBJECT_SOURCES
    ]
    runtime_sources.property_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.PROPERTY_RUNTIME_SOURCES
    ]
    runtime_sources.shared_memory_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.SHARED_MEMORY_SOURCES
    ]
    runtime_sources.matrix_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.MATRIX_RUNTIME_SOURCES
    ]
    runtime_sources.regex_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.REGEX_RUNTIME_SOURCES
    ]
    runtime_sources.digest_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.DIGEST_SOURCES
    ]
    runtime_sources.async_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.ASYNC_RUNTIME_SOURCES
    ]
    runtime_sources.generator_runtime_inputs = lambda: [
        str((objects / Path(source).name).with_suffix(".o")) for source in runtime_sources.GENERATOR_RUNTIME_SOURCES
    ]
    archive = objects / RUNTIME_ARCHIVE
    members = archive_members(archive)
    link = main.link_command

    def link_archive(compiler: str, inputs: Sequence[str], *rest: Any, **options: Any) -> list[str]:
        others = [path for path in inputs if path not in members]
        # What the program refers to comes first: the linker reads an archive once.
        return link(compiler, [*others, str(archive)] if len(others) < len(inputs) else others, *rest, **options)

    main.link_command = link_archive
    # The harness builds this library for a program that needs it; a compiler without it builds its own.
    if (library := objects / COMPTIME_RUNTIME).is_file():
        Runner.runtime = lambda self, *, full=False: library  # type: ignore[method-assign]


def use_limits(case_seconds: float, attempt_seconds: float) -> None:
    """Give an endless case less time than a user gets, for a test that would only wait."""
    process.CASE_SECONDS = runner.CASE_SECONDS = test_runner.CASE_SECONDS = case_seconds
    runner.ATTEMPT_SECONDS = attempt_seconds


if __name__ == "__main__":
    # The same for every program, and kept by the compiler: the core module and the state of the compiler's own files.
    core_declarations()
    compiler_states()
    gc.freeze()
    for request in sys.stdin:
        objects, limits, *rest = json.loads(request)
        archive_members(Path(objects) / RUNTIME_ARCHIVE)  # Kept for the next programs.
        child = os.fork()
        if child == 0:
            use_objects(Path(objects))
            if limits:
                use_limits(*limits)
            compile_in_child(*rest)
        print(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), flush=True)
