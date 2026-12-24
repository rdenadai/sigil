"""Sigil compiler CLI.

Pipeline: lex -> parse -> analyze -> codegen -> LLVM tooling (opt, llc, cc).
Validates input (extension, symlink, size), manages build artifacts, and
supports --run to execute the compiled binary.

Two non-codegen modes are also supported:

  --check         Stop after semantic analysis. Does not write build artifacts
                  or invoke any LLVM tool. Safe to call on dirty or partial
                  sources. Exits 1 when it reports an error.

  --format=json   Emit a machine-readable envelope on stdout instead of
                  human-readable text: diagnostics with --check (always used
                  by the VS Code extension), test results with --test.

  --test          Compile the tests of a file, or of every test file under a
                  directory, and run each test in its own process. See
                  src/test_runner.py.
"""

import re
import subprocess
import sys
import traceback
from argparse import ArgumentParser, Namespace
from hashlib import sha256
from pathlib import Path

from src import diagnostics
from src.build_cache import BuildCache, cache_key
from src.build_files import BuildFiles, link_or_copy
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.cli.project import display_path, find_project
from src.cli.c_header import render_header
from src.cli.entry import complete_entry, has_c_exports
from src.cli.toolchain import (
    LinkOptions,
    add_emit_argument,
    add_link_arguments,
    archive_command,
    export_list,
    is_msvc,
    libuv_flags,
    link_command,
    link_options,
    shared_library_command,
    shared_library_suffix,
)
from src.dump import dump
from src.lexer import Lexer
from src.module_graph import load_module_graph, read_module_bytes
from src.comptime.runner import Runner
from src.module_compiler import analyze_module_graph, c_exports, compile_module_graph
from src.packages import load_packages
from src.parser import Parser
from src.parser.schema import ASTType, ParserError
from src.properties import add_property_arguments, property_settings

# Maximum accepted input file size (10 MiB)
MAX_INPUT_BYTES = 10 * 1024 * 1024

# C runtime files linked into every program
RUNTIME_SOURCES = (
    "ownership.c",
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
# The libuv wait backend and the natives that wait on it, linked with libuv only into programs that run an event
# loop or use such natives.
EVENT_LOOP_SOURCES = ("tasks/uv_backend.c", "std/io.c", "std/net.c", "std/streams.c", "std/process.c")
EVENT_LOOP_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:io|net|stream|process)_", re.MULTILINE)

# The natives of std.fs and of the files and buffers of std.io, linked only into programs that import one of them.
FILE_RUNTIME_SOURCES = ("std/fs.c", "std/files.c")
FILE_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_(?:fs|file)_", re.MULTILINE)

# The natives of std.env, linked only into programs that import it.
ENV_RUNTIME_SOURCES = ("std/env.c",)
ENV_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_env_", re.MULTILINE)

# The natives of std.shared, linked only into programs that import it.
SHARED_MEMORY_SOURCES = ("std/shared.c",)
SHARED_MEMORY_SYMBOLS = re.compile(r"^declare [^\n]*@sigil_shared_", re.MULTILINE)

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


def file_runtime_inputs() -> list[str]:
    """Return the C sources of std.fs; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in FILE_RUNTIME_SOURCES]


def env_runtime_inputs() -> list[str]:
    """Return the C sources of std.env; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in ENV_RUNTIME_SOURCES]


def shared_memory_inputs() -> list[str]:
    """Return the C sources of std.shared; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in SHARED_MEMORY_SOURCES]


def worker_runtime_inputs() -> list[str]:
    """Return the C sources of std.worker; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in WORKER_RUNTIME_SOURCES]


def matrix_runtime_inputs() -> list[str]:
    """Return the C sources of Matrix; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in MATRIX_RUNTIME_SOURCES]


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
    uses_async = waits or any(module.get("uses_async") for module in analyses.values())
    return {
        "async_runtime": uses_async,
        "event_loop": waits or (uses_async and _runs_root_task(analyses, root_name, test_mode=test_mode)),
        "files": FILE_SYMBOLS.search(llvm_ir) is not None,
        "environment": ENV_SYMBOLS.search(llvm_ir) is not None,
        "shared_memory": SHARED_MEMORY_SYMBOLS.search(llvm_ir) is not None,
        "workers": workers,
        "matrices": MATRIX_SYMBOLS.search(llvm_ir) is not None,
        "properties": PROPERTY_SYMBOLS.search(llvm_ir) is not None,
        "generators": any(module.get("uses_generators") for module in analyses.values()),
        "optimize": optimize,
    }


# The runtime reads one block of memory as several types, and an overflow of its counters must not be undefined.
OPTIMIZED_RUNTIME = ("-O2", "-fno-strict-aliasing", "-fwrapv")


def generator_runtime_inputs() -> list[str]:
    """Return the C sources of the generator runtime; tests can supply prebuilt objects instead."""
    runtime_dir = Path(__file__).with_name("runtime")
    return [str(runtime_dir / source) for source in GENERATOR_RUNTIME_SOURCES]


def c_compiler() -> str:
    """Returns the platform-appropriate C compiler command name."""
    if sys.platform.startswith("darwin"):
        return "clang"
    if sys.platform.startswith("win"):
        return "cl.exe"
    return "cc"


def run_command(
    command: list[str], capture_output: bool = True, timeout: int | None = 60, check: bool = True
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess with captured output and timeout defaults."""
    try:
        result = subprocess.run(
            command,
            check=check,
            text=True,
            capture_output=capture_output,
            timeout=timeout,
        )
    except FileNotFoundError:
        print(f"Command not found: {command[0]}", file=sys.stderr)
        raise SystemExit(1)
    except subprocess.TimeoutExpired as exc:
        print(f"Error: command {' '.join(command)} timed out after {timeout}s", file=sys.stderr)
        raise SystemExit(124) from exc
    except subprocess.CalledProcessError as exc:
        print(f"Error executing command: {' '.join(command)}", file=sys.stderr)
        if exc.stdout:
            print("--- stdout ---", file=sys.stderr)
            print(exc.stdout, file=sys.stderr)
        if exc.stderr:
            print("--- stderr ---", file=sys.stderr)
            print(exc.stderr, file=sys.stderr)
        raise SystemExit(exc.returncode) from exc
    return result


def link_program(
    obj_path: Path,
    exec_path: Path,
    build_dir: Path,
    link: LinkOptions,
    *,
    async_runtime: bool = False,
    event_loop: bool = False,
    files: bool = False,
    environment: bool = False,
    shared_memory: bool = False,
    workers: bool = False,
    matrices: bool = False,
    properties: bool = False,
    generators: bool = False,
    optimize: bool = False,
) -> bool:
    """Link a program object with the C runtime; print the problem and return False when the runtime is not ready.

    `async_runtime` adds the fiber and Task executor sources; `event_loop` also adds the libuv wait backend and
    libuv; `files`, like `event_loop`, adds the natives of std.fs; `environment` adds those of std.env;
    `shared_memory` adds those of std.shared; `matrices` adds those of Matrix; `properties` adds those of property
    tests; `generators` adds the generator runtime; `optimize` compiles the runtime with optimizations.
    Other programs link as before.
    """
    from src.runtime_build import cached_runtime_inputs

    compiler = c_compiler()
    inputs, cflags, libraries = _runtime_sources(
        compiler,
        async_runtime=async_runtime,
        event_loop=event_loop,
        files=files,
        environment=environment,
        shared_memory=shared_memory,
        workers=workers,
        matrices=matrices,
        properties=properties,
        generators=generators,
        optimize=optimize,
    )
    link = link.extended(libraries)
    try:
        runtime_objects = cached_runtime_inputs(inputs, build_dir, compiler, run_command, cflags=cflags)
    except OSError as error:
        print(f"Error preparing C runtime: {error}", file=sys.stderr)
        return False
    run_command(link_command(compiler, [str(obj_path), *runtime_objects], str(exec_path), link, cflags=cflags))
    return True


def _runtime_sources(
    compiler: str,
    *,
    async_runtime: bool,
    event_loop: bool,
    files: bool,
    environment: bool,
    shared_memory: bool,
    workers: bool,
    matrices: bool,
    properties: bool,
    generators: bool,
    optimize: bool,
) -> tuple[list[str], list[str], LinkOptions]:
    """The C runtime inputs, their compile flags, and the libraries they need."""
    inputs = runtime_inputs()
    cflags: list[str] = []
    libraries = LinkOptions()
    if async_runtime:
        inputs += async_runtime_inputs()
    if event_loop:
        cflags, libraries = libuv_flags(compiler)
        inputs += event_loop_inputs()
    # The async natives of std.io and the natives of std.shared use the errors and the byte lists of files.
    if files or event_loop or shared_memory:
        inputs += file_runtime_inputs()
    if environment:
        inputs += env_runtime_inputs()
    if shared_memory:
        inputs += shared_memory_inputs()
        if sys.platform.startswith("linux"):
            # glibc before 2.34 has shm_open in a library of its own.
            libraries = libraries.extended(LinkOptions(("rt",)))
    if workers:
        cflags = [*cflags, "-pthread"]
        inputs += worker_runtime_inputs()
    if matrices:
        inputs += matrix_runtime_inputs()
    if properties:
        inputs += property_runtime_inputs()
    if generators:
        inputs += generator_runtime_inputs()
    if optimize and not is_msvc(compiler):
        cflags = [*cflags, *OPTIMIZED_RUNTIME]
    # Async Tasks and generators share the fiber runtime: link each source once.
    return list(dict.fromkeys(inputs)), cflags, libraries


def archive_library(
    obj_path: Path,
    library_path: Path,
    build_dir: Path,
    *,
    async_runtime: bool = False,
    event_loop: bool = False,
    files: bool = False,
    environment: bool = False,
    shared_memory: bool = False,
    workers: bool = False,
    matrices: bool = False,
    properties: bool = False,
    generators: bool = False,
    optimize: bool = False,
) -> bool:
    """Pack the program object and the C runtime into a static library that a C program links.

    The runtime flags match `link_program`. A library with the event loop holds the libuv wait backend but not
    libuv itself: the C program links libuv.
    """
    from src.runtime_build import cached_runtime_inputs

    compiler = c_compiler()
    inputs, cflags, _ = _runtime_sources(
        compiler,
        async_runtime=async_runtime,
        event_loop=event_loop,
        files=files,
        environment=environment,
        shared_memory=shared_memory,
        workers=workers,
        matrices=matrices,
        properties=properties,
        generators=generators,
        optimize=optimize,
    )
    try:
        runtime_objects = cached_runtime_inputs(inputs, build_dir, compiler, run_command, cflags=cflags)
    except OSError as error:
        print(f"Error preparing C runtime: {error}", file=sys.stderr)
        return False
    if is_msvc(compiler) and any(path.endswith(".c") for path in runtime_objects):
        # cl.exe builds the runtime in each link; a library needs its objects.
        run_command([compiler, "/nologo", "/c", *cflags, *runtime_objects, f"/Fo{build_dir}\\"])
        runtime_objects = [str(build_dir / Path(path).with_suffix(".obj").name) for path in runtime_objects]
    if library_path.exists():
        library_path.unlink()
    run_command(archive_command(compiler, [str(obj_path), *runtime_objects], str(library_path)))
    return True


def shared_library(
    obj_path: Path,
    library_path: Path,
    build_dir: Path,
    link: LinkOptions,
    exports: list[str],
    *,
    async_runtime: bool = False,
    event_loop: bool = False,
    files: bool = False,
    environment: bool = False,
    shared_memory: bool = False,
    workers: bool = False,
    matrices: bool = False,
    properties: bool = False,
    generators: bool = False,
    optimize: bool = False,
) -> bool:
    """Link the program object and a private, position-independent copy of the runtime into a shared library.

    Unlike a static library, it links its own dependencies, libuv included, and only the C exports stay visible.
    """
    from src.runtime_build import cached_runtime_inputs

    compiler = c_compiler()
    if is_msvc(compiler):
        print("Error: --emit=shared is not supported with cl.exe yet; use --emit=staticlib", file=sys.stderr)
        return False
    inputs, cflags, libraries = _runtime_sources(
        compiler,
        async_runtime=async_runtime,
        event_loop=event_loop,
        files=files,
        environment=environment,
        shared_memory=shared_memory,
        workers=workers,
        matrices=matrices,
        properties=properties,
        generators=generators,
        optimize=optimize,
    )
    link = link.extended(libraries)
    try:
        runtime_objects = cached_runtime_inputs(inputs, build_dir, compiler, run_command, cflags=[*cflags, "-fPIC"])
    except OSError as error:
        print(f"Error preparing C runtime: {error}", file=sys.stderr)
        return False
    exports_file = library_path.parent / f"{library_path.name}.exports"
    exports_file.write_text(export_list(exports))
    run_command(
        shared_library_command(compiler, [str(obj_path), *runtime_objects], str(library_path), link, str(exports_file))
    )
    return True


def build_parser() -> ArgumentParser:
    """Return the `sigilc` argument parser. Its flags are the VS Code extension contract."""
    parser = ArgumentParser(prog="sigilc")
    parser.add_argument("file", type=Path, help="File to be processed")
    parser.add_argument("--run", action="store_true", help="Run the generated executable")
    parser.add_argument(
        "--optimize",
        "--optm",
        dest="optimize",
        action="store_true",
        help="Optimize the generated LLVM IR",
    )
    parser.add_argument("--check", action="store_true", help="Stop after semantic analysis; do not codegen")
    parser.add_argument("--verify", action="store_true", help="Prove contracts and refinements with z3; warn otherwise")
    parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format. json requires --check or --test.",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Print tokens, AST, analyzer result, and LLVM IR to stdout"
    )
    parser.add_argument("--build-dir", type=Path, default=Path("build"), help="Directory for build artifacts")
    parser.add_argument(
        "--test", action="store_true", help="Run the tests of the file, or of every test file under the directory"
    )
    parser.add_argument("--filter", help="With --test, run only the tests whose name contains this text")
    parser.add_argument("--no-capture", action="store_true", help="With --test, show the output of passing tests")
    parser.add_argument("--fail-fast", action="store_true", help="With --test, stop after the first failing test")
    add_property_arguments(parser)
    add_link_arguments(parser)
    add_emit_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: compiles a .sl file to a native executable.

    Stages: input validation -> lex -> parse -> analyze -> LLVM IR ->
    optional opt -O3 -> llc (object) -> C compiler (link). With --run,
    executes the resulting binary. With --verbose, prints tokens, AST,
    analysis result, and IR to stdout.

    --check stops after semantic analysis (no codegen, no build artifacts,
    no LLVM tooling). With --format=json, errors are emitted as a structured
    JSON envelope on stdout and the exit status is 0; otherwise
    human-readable text is printed to stderr and the exit status is 1 when
    there are errors.

    Arguments after `--` go to the program that --run starts.

    Returns:
        0 when analysis succeeds (with or without diagnostics), 1 on
        validation/pipeline failure, 124 on timeout.
    """
    arguments = sys.argv[1:] if argv is None else argv
    program_args: list[str] = []
    if "--" in arguments:
        split = arguments.index("--")
        arguments, program_args = arguments[:split], arguments[split + 1 :]
    args = build_parser().parse_args(arguments)
    args.program_args = program_args
    if program_args and not args.run:
        print("Error: arguments after -- require --run", file=sys.stderr)
        return 1

    if args.test:
        if args.check or args.run or args.emit or args.verify:
            print("Error: --test cannot be combined with --check, --run, --emit, --verify", file=sys.stderr)
            return 1
        from src.test_runner import run_tests

        return run_tests(
            args.file,
            args.build_dir,
            name_filter=args.filter,
            capture=not args.no_capture,
            optimize=args.optimize,
            link=link_options(args),
            fail_fast=args.fail_fast,
            json_output=args.format == "json",
            properties=property_settings(args),
        )
    if args.filter is not None or args.no_capture or args.fail_fast:
        print("Error: --filter, --no-capture, and --fail-fast require --test", file=sys.stderr)
        return 1
    if any(value is not None for value in (args.cases, args.seed, args.max_shrinks)):
        print("Error: --cases, --seed, and --max-shrinks require --test", file=sys.stderr)
        return 1
    if args.emit and args.check:
        print("Error: --emit cannot be combined with --check", file=sys.stderr)
        return 1
    if args.emit and "exe" in args.emit and {"staticlib", "shared"} & set(args.emit):
        print("Error: --emit=exe and a library (staticlib, shared) need separate builds", file=sys.stderr)
        return 1
    if args.run and args.emit and "exe" not in args.emit:
        print("Error: --run requires --emit=exe", file=sys.stderr)
        return 1

    if args.format == "json" and not args.check:
        print("Error: --format=json requires --check or --test", file=sys.stderr)
        return 1
    return run_pipeline(args)


def build_dir_for(input_file: Path, build_dir_arg: Path) -> Path:
    """Return the build folder of a source: a relative `--build-dir` resolves from the source's folder."""
    return build_dir_arg if build_dir_arg.is_absolute() else input_file.parent.resolve() / build_dir_arg


def run_pipeline(args: Namespace) -> int:
    """Compile `args.file`; with `args.run`, run it and return its exit status."""
    input_file: Path = args.file
    if input_file.suffix.lower() != ".sl" and not getattr(args, "any_extension", False):
        print("Error: Input file must have a .sl extension.", file=sys.stderr)
        return 1

    if not input_file.exists():
        print(f"Error: File '{input_file}' not found.", file=sys.stderr)
        return 1

    if input_file.is_symlink():
        print(f"Error: refusing to follow symlink '{input_file}'.", file=sys.stderr)
        return 1

    if not input_file.is_file():
        print(f"Error: File '{input_file}' is not a regular file.", file=sys.stderr)
        return 1

    source_dir = input_file.parent.resolve()
    source_path = source_dir / input_file.name
    try:
        source_bytes = read_module_bytes(source_dir, source_path, MAX_INPUT_BYTES)
        source_bytes.decode("utf-8")
    except OverflowError:
        print(f"Error: input file exceeds the {MAX_INPUT_BYTES}-byte size limit.", file=sys.stderr)
        return 1
    except (OSError, UnicodeError) as exc:
        print(f"Error reading file '{input_file}': {exc}", file=sys.stderr)
        return 1

    build_dir_path = build_dir_for(input_file, args.build_dir)
    # --check does not touch the filesystem: the VS Code extension calls it on every keystroke, and it must not
    # create folders in the user's workspace.
    if args.check:
        return _compile(args, source_path, source_bytes, build_dir_path, build_dir_path)
    names = [name.format(input_file.stem) for name in _ARTIFACTS]
    try:
        files = _prepare_build_dir(build_dir_path, names, source_path)
    except OSError as error:
        print(f"Error: cannot write to build dir '{build_dir_path}': {error.strerror}", file=sys.stderr)
        return 1
    if files is None:
        return 1
    program = input_file.stem
    try:
        try:
            status = _compile(args, source_path, source_bytes, files.folder, files.private)
        finally:
            files.publish(names, keep=program)  # Also what a failed build wrote, to look into.
        if status == 0 and getattr(args, "program_copy", None) is not None:
            link_or_copy(files.private / program, args.program_copy)
        if status != 0 or not args.run:
            return status
        command = [str(files.private / program), *getattr(args, "program_args", [])]
        return run_command(command, timeout=10, check=False, capture_output=False).returncode
    finally:
        files.remove()


# The files of a build folder for one program, by the stem of its source.
_ARTIFACTS = (
    "{}_tokens.txt",
    "{}_ast.txt",
    "{}.ll",
    "{}_opt.ll",
    "{}.o",
    "{}",
    "{}.h",
    "{}.lib" if is_msvc(c_compiler()) else "lib{}.a",
    f"lib{{}}{shared_library_suffix()}",
    f"lib{{}}{shared_library_suffix()}.exports",
)


def _prepare_build_dir(build_dir_path: Path, names: list[str], source_path: Path) -> BuildFiles | None:
    """Create the build folder and drop the files of an earlier build; print the problem when it cannot be used."""
    if build_dir_path.is_symlink():
        print(f"Error: refusing to operate on symlinked build dir '{build_dir_path}'.", file=sys.stderr)
        return None
    # A script named `build`, or a file of that name beside it, takes the default build folder's place.
    if build_dir_path.exists() and not build_dir_path.is_dir():
        print(f"Error: build dir '{build_dir_path}' is not a directory; pass --build-dir", file=sys.stderr)
        return None

    build_dir = build_dir_path.resolve(strict=False)
    build_dir.mkdir(parents=True, exist_ok=True)
    if build_dir.is_symlink():
        print(f"Error: refusing to operate on symlinked build dir '{build_dir}'.", file=sys.stderr)
        return None
    for name in names:
        artifact = build_dir_path / name
        # A script without `.sl` shares its name with its executable when built in its own folder.
        if build_dir / name == source_path:
            print(f"Error: build artifact '{artifact}' would overwrite the source file.", file=sys.stderr)
            return None
        if artifact.is_symlink():
            print(f"Error: refusing to overwrite symlinked artifact '{artifact}'.", file=sys.stderr)
            return None
        artifact.unlink(missing_ok=True)
    return BuildFiles(build_dir)


def _compile(args: Namespace, source_path: Path, source_bytes: bytes, build_dir: Path, folder: Path) -> int:
    """Run the pipeline and write the artifacts into `folder`; the caches are in `build_dir`."""
    input_file: Path = args.file
    source_code = source_bytes.decode("utf-8")
    size = len(source_bytes)
    name = input_file.stem
    paths = [folder / artifact.format(name) for artifact in _ARTIFACTS]
    token_path, ast_path, ll_path, opt_ll_path, obj_path, exec_path, header_path, library_path, shared_path, _ = paths
    emit = set(getattr(args, "emit", None) or ["exe"])

    # Each pipeline stage collects errors into a shared list rather than
    # bailing at the first failure. --check emits all of them in one
    # envelope; the legacy code path prints to stderr and exits non-zero.
    errors: list[BaseException] = []

    # Text output in a project names every file by its path from the working directory, like `sigil test`. The
    # `--check --format=json` envelope is the editor contract, spawned from any directory: it keeps the bare entry
    # name and module paths from the module root.
    project = None
    # A broken sigil.toml still lets the file's own lexer and parser errors show; it only stops module loading.
    project_error: SemanticError | None = None
    try:
        project = find_project(source_path)
    except SemanticError as error:
        project_error = error
    named_from_cwd = project is not None and args.format != "json"
    filename = display_path(input_file) if named_from_cwd else input_file.name

    try:
        tokens = Lexer(filename=filename, lines=source_code.splitlines()).tokenize()
    except* SyntaxError as eg:
        errors.extend(eg.exceptions)
        tokens = []
    if not args.check and not errors:
        if args.verbose:
            print("Tokens:")
            print("-" * 20)
            print(dump(tokens, pretty=True))
        token_path.write_text("\n".join(map(str, tokens)))

    ast = None
    if not errors:
        try:
            p = Parser(tokens, source_code.splitlines())
            p.parse()
            ast = p.ast
        except* ParserError as eg:
            errors.extend(eg.exceptions)
    if project_error is not None:
        errors.insert(0, project_error)
    if not args.check and ast is not None and not errors:
        if args.verbose:
            print("\nAST:")
            print("-" * 20)
            print(dump(ast, pretty=True))
        ast_path.write_text(dump(ast))

    module_graph = None
    if not errors and ast is not None:
        try:
            module_graph = load_module_graph(
                source_path,
                ast,
                MAX_INPUT_BYTES,
                entry_size=size,
                entry_digest=sha256(source_bytes).hexdigest(),
                root=project.root if project is not None else None,
                entry_filename=filename,
                display=display_path if named_from_cwd else None,
                packages=load_packages(source_path, project, source_code),
            )
        except* (SemanticError, TypeMismatchError, ParserError, SyntaxError) as eg:
            errors.extend(eg.exceptions)

    nothing_to_run = None
    # With C exports, the main can be in a C object that `--link-arg` names.
    has_c_main = bool(getattr(args, "link_arg", [])) and module_graph is not None and has_c_exports(module_graph)
    if not args.check and not errors and ast is not None and "exe" in emit and not has_c_main:
        nothing_to_run = complete_entry(ast["body"], filename)

    build_cache = BuildCache(build_dir)
    key = None
    must_verify = getattr(args, "verify", False)
    if (
        not must_verify
        and not args.check
        and not errors
        and nothing_to_run is None
        and emit == {"exe"}
        and not args.verbose
    ):
        assert module_graph is not None
        key = cache_key(module_graph, optimize=args.optimize, has_c_main=has_c_main)
    cached = build_cache.load(key)
    if cached is not None:
        cached.write(ll_path, opt_ll_path, obj_path)
        if not link_program(obj_path, exec_path, build_dir, link_options(args), **cached.runtime_options):
            return 1
        return 0

    analysis = None
    module_analyses = None
    if not errors and ast is not None:
        try:
            if module_graph is None:
                raise RuntimeError("Module graph is missing after successful parsing")
            comptime = Runner(build_dir, check=args.check)
            module_analyses = analyze_module_graph(
                module_graph, comptime, check=args.check, optimize=args.optimize and not args.check
            )
            analysis = module_analyses[module_graph.root_name]
        except* (SemanticError, TypeMismatchError) as eg:
            errors.extend(eg.exceptions)
    if not args.check and not errors:
        if args.verbose:
            print("\nSemantic Analysis:")
            print("-" * 20)
            print(dump(analysis, pretty=True))
            for line in (analysis or {}).get("evaluated_calls", ()):
                print(f"Evaluated: {line}")

    failed = bool(errors)
    if must_verify and module_graph is not None and module_analyses is not None and not failed:
        from src.verification import verify

        report = verify(module_graph, module_analyses)
        errors, failed = report.findings, report.failed
        if args.format != "json" and not failed:
            print(report.summary, file=sys.stderr)

    if args.check:
        if args.format == "json":
            # The editor reads the result from the envelope, so a completed check exits 0.
            diagnostics.emit(errors, file=filename, out=sys.stdout)
            return 0
        sys.stderr.write(diagnostics.render_text(errors, file=filename, source=source_code))
        return 1 if failed else 0

    if errors:
        sys.stderr.write(diagnostics.render_text(errors, file=filename, source=source_code))
    if failed:
        return 1

    if nothing_to_run is not None:
        print(f"Error: {nothing_to_run}", file=sys.stderr)
        return 1

    if module_graph is None or module_analyses is None:
        raise RuntimeError("Module analysis is missing after successful semantic analysis")
    if "header" in emit:
        header_path.write_text(render_header(name, c_exports(module_graph, module_analyses)))
        if emit == {"header"}:
            return 0
    root_body = module_analyses[module_graph.root_name]["body"]
    library = emit & {"staticlib", "shared"}
    if library and any(node.type == ASTType.MAIN_DECLARATION for node in root_body):
        kind = min(library)
        print(f"Error: --emit={kind} builds a library for C; remove main from '{input_file}'.", file=sys.stderr)
        return 1
    from src.codegen.base import CodegenError

    try:
        llvm_ir = compile_module_graph(module_graph, module_analyses, library=bool(library))
    except (CodegenError, RuntimeError) as error:
        print(f"Error: LLVM code generation failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        # Any other exception is a compiler bug: report it as a diagnostic, not a traceback.
        print(f"Error: internal compiler error in code generation: {error!r}", file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        return 1
    if args.verbose:
        print("\nLLVM IR:")
        print("-" * 20)
        print(llvm_ir)

    if not llvm_ir:
        print("Error: LLVM IR generation failed.", file=sys.stderr)
        return 1

    ll_path.write_text(llvm_ir)

    output_ll = ll_path
    if args.optimize:
        run_command(["opt", "-O3", "-S", str(ll_path), "-o", str(opt_ll_path)], timeout=120)
        output_ll = opt_ll_path

    # A library is linked into programs that may be position independent, or loaded at any address.
    relocation = ["-relocation-model=pic"] if library else []
    run_command(["llc", str(output_ll), *relocation, "-filetype=obj", "-o", str(obj_path)], timeout=60)
    runtime_options = runtime_link_options(module_analyses, module_graph.root_name, llvm_ir, optimize=args.optimize)
    build_cache.save(key, ll_path, opt_ll_path, obj_path, runtime_options)
    if "staticlib" in emit and not archive_library(obj_path, library_path, build_dir, **runtime_options):
        return 1
    if "shared" in emit:
        exports = [symbol.c_function.symbol for symbol in c_exports(module_graph, module_analyses) if symbol.c_function]
        if not shared_library(obj_path, shared_path, build_dir, link_options(args), exports, **runtime_options):
            return 1
    if "exe" in emit and not link_program(obj_path, exec_path, build_dir, link_options(args), **runtime_options):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
