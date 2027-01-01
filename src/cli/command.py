"""The `sigil` command: subcommands over the compiler pipeline and the test runner.

`sigil <file.sl> [args...]` is short for `sigil run <file.sl> [args...]`, so a
script can start with `#!/usr/bin/env sigil`. Any existing file that is not
named like a subcommand runs the same way, so a script needs no `.sl`
extension. Compiler options go before the file; every argument after it goes
to the program, with one leading `--` dropped.
"""

from __future__ import annotations

import os
import shutil
import sys
from argparse import REMAINDER, ArgumentParser, Namespace
from collections.abc import Iterator
from contextlib import contextmanager
from os.path import isfile
from pathlib import Path
from tempfile import mkdtemp

from src.cli.proofs import add_removal_argument
from src.cli.sanitizers import add_sanitize_argument
from src.cli.toolchain import add_emit_argument, add_link_arguments, link_options
from src.packages.commands import PACKAGE_COMMANDS, add_package_commands, prepare, run_package_command
from src.properties import add_property_arguments, property_settings

COMMANDS = ("run", "build", "check", "test", "fmt", "lint", *PACKAGE_COMMANDS)


def _add_build_options(parser: ArgumentParser) -> None:
    parser.add_argument("--optimize", action="store_true", help="Optimize the generated LLVM IR")
    parser.add_argument("--build-dir", type=Path, default=Path("build"), help="Directory for build artifacts")
    add_link_arguments(parser)


def _add_target_argument(parser: ArgumentParser) -> None:
    """Name the target of the build. The reference builds for the machine that runs it."""
    parser.add_argument(
        "--target",
        metavar="TRIPLE",
        help="Build for another target (for example aarch64-linux-gnu)",
    )


def _add_verify_argument(
    parser: ArgumentParser, help: str = "Prove contracts and refinements with a solver; warn otherwise"
) -> None:
    parser.add_argument("--verify", action="store_true", help=help)


def _parser() -> ArgumentParser:
    parser = ArgumentParser(prog="sigil", description="Compile, run, check, test, format, and lint Sigil programs.")
    commands = parser.add_subparsers(dest="command", metavar="<command>", required=True)

    run = commands.add_parser("run", help="Compile a file and run it")
    _add_build_options(run)
    _add_target_argument(run)
    run.add_argument("--verbose", action="store_true", help="Print tokens, AST, analyzer result, and LLVM IR")
    run.add_argument("file", type=Path, help="Program to run")
    run.add_argument("program_args", nargs=REMAINDER, help="Arguments passed to the program")

    build = commands.add_parser("build", help="Compile a file to a native executable")
    _add_build_options(build)
    _add_target_argument(build)
    build.add_argument("--verbose", action="store_true", help="Print tokens, AST, analyzer result, and LLVM IR")
    add_emit_argument(build)
    _add_verify_argument(build)
    add_removal_argument(build)
    build.add_argument("file", type=Path, help="Program to compile")

    check = commands.add_parser("check", help="Stop after semantic analysis; write nothing")
    _add_verify_argument(check)
    check.add_argument("--format", choices=["text", "json"], default="text", help="Diagnostic output format")
    check.add_argument("file", type=Path, help="Program to check")

    test = commands.add_parser("test", help="Run the tests of a file or of every test file under a directory")
    _add_build_options(test)
    test.add_argument("--filter", help="Run only the tests whose name contains this text")
    test.add_argument("--no-capture", action="store_true", help="Show the output of passing tests")
    test.add_argument("--fail-fast", action="store_true", help="Stop after the first failing test")
    add_property_arguments(test)
    add_sanitize_argument(test)
    _add_verify_argument(test, "Also let the solver look for arguments that make a test with parameters fail")
    test.add_argument("--format", choices=["text", "json"], default="text", help="Test result output format")
    test.add_argument("file", type=Path, help="Test file or directory")

    fmt = commands.add_parser("fmt", help="Format source files in place")
    mode = fmt.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="List the files that would change; write nothing")
    mode.add_argument("--diff", action="store_true", help="Print the changes as a unified diff; write nothing")
    mode.add_argument("--stdin", action="store_true", help="Format standard input to standard output")
    fmt.add_argument("--format", choices=["text", "json"], default="text", help="Error output format with --stdin")
    fmt.add_argument("paths", nargs="*", type=Path, help="Files or directories (default: the current directory)")

    lint = commands.add_parser("lint", help="Report lint findings in files and directories")
    lint.add_argument("--format", choices=["text", "json"], default="text", help="Diagnostic output format")
    lint.add_argument("--fix", action="store_true", help="Remove unused names from `from` imports")
    lint.add_argument("paths", nargs="*", type=Path, help="Files or directories (default: the current directory)")
    add_package_commands(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] not in COMMANDS and (arguments[0].lower().endswith(".sl") or isfile(arguments[0])):
        arguments = ["run", *arguments]
    args = _parser().parse_args(arguments)
    if args.command in ("build", "run") and getattr(args, "target", None):
        # The native compiler builds for another target; the reference builds for the machine that runs it.
        # The packages have a target of their own, which this check does not touch.
        print(
            "Error: the reference compiler builds for the machine that runs it; "
            "the native compiler builds for another target.",
            file=sys.stderr,
        )
        return 1
    if args.command == "fmt":
        from src.formatter.command import run_fmt

        return run_fmt(args.paths, check=args.check, diff=args.diff, stdin=args.stdin, output_format=args.format)
    if args.command == "lint":
        from src.linter import run_lint

        return run_lint(args.paths, output_format=args.format, fix=args.fix)

    from src import main as compiler

    if args.command in PACKAGE_COMMANDS:
        return run_package_command(args)
    if args.command != "check" and prepare(args.file) != 0:
        return 1
    if args.command == "test":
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
            verify=args.verify,
            sanitize=args.sanitize is not None,
        )
    pipeline = Namespace(
        file=args.file,
        run=False,
        check=args.command == "check",
        format=getattr(args, "format", "text"),
        optimize=getattr(args, "optimize", False),
        verbose=getattr(args, "verbose", False),
        verify=getattr(args, "verify", False),
        build_dir=getattr(args, "build_dir", Path("build")),
        link_lib=getattr(args, "link_lib", []),
        link_search=getattr(args, "link_search", []),
        link_arg=getattr(args, "link_arg", []),
        emit=getattr(args, "emit", None),
        # `sigil` runs scripts with any name; `sigilc` keeps requiring `.sl`.
        any_extension=True,
    )
    if args.command == "check":
        return compiler.run_pipeline(pipeline)
    build_dir = compiler.build_dir_for(args.file, args.build_dir)
    if not args.file.is_file() or build_dir.is_symlink() or build_dir.exists() and not build_dir.is_dir():
        return compiler.run_pipeline(pipeline)  # It reports the problem.
    try:
        build_dir.mkdir(parents=True, exist_ok=True)
        lock = _open_lock(build_dir / f".{args.file.stem}.lock")
        private = Path(mkdtemp(dir=build_dir, prefix=".run-")) if args.command == "run" else None
    except OSError as error:
        print(f"Error: cannot write to build dir '{build_dir}': {error.strerror}", file=sys.stderr)
        return 1
    if private is None:
        with _locked(lock):
            return compiler.run_pipeline(pipeline)
    # Runs of one script can overlap: each compiles under the lock and runs its own copy of the program.
    program = pipeline.program_copy = private / args.file.stem
    try:
        with _locked(lock):
            status = compiler.run_pipeline(pipeline)
        if status != 0:
            return status
        # A script runs as long as it needs; only `sigilc --run` keeps its time limit.
        result = compiler.run_command(
            [str(program), *args.program_args], timeout=None, check=False, capture_output=False
        )
    finally:
        shutil.rmtree(private, ignore_errors=True)
    # A shell reports a program killed by signal N as 128 + N.
    return 128 - result.returncode if result.returncode < 0 else result.returncode


def _open_lock(path: Path) -> int | None:
    """Open a lock file; without POSIX locks there is none, and runs are not serialized."""
    return os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600) if os.name == "posix" else None


@contextmanager
def _locked(descriptor: int | None) -> Iterator[None]:
    """Hold an exclusive lock on an open lock file, and close it."""
    if descriptor is None:
        yield
        return
    from fcntl import LOCK_EX, flock

    try:
        flock(descriptor, LOCK_EX)
        yield
    finally:
        os.close(descriptor)
