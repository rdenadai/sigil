"""The `sigil` command: subcommands over the compiler pipeline and the test runner.

`sigil <file.sl> [args...]` is short for `sigil run <file.sl> [args...]`, so a
script can start with `#!/usr/bin/env sigil`. Compiler options go before the
file; every argument after it goes to the program, with one leading `--`
dropped.
"""

from __future__ import annotations

import sys
from argparse import REMAINDER, ArgumentParser, Namespace
from pathlib import Path

from src.cli.toolchain import add_link_arguments, link_options

COMMANDS = ("run", "build", "check", "test")


def _add_build_options(parser: ArgumentParser) -> None:
    parser.add_argument("--optimize", action="store_true", help="Optimize the generated LLVM IR")
    parser.add_argument("--build-dir", type=Path, default=Path("build"), help="Directory for build artifacts")
    add_link_arguments(parser)


def _parser() -> ArgumentParser:
    parser = ArgumentParser(prog="sigil", description="Compile, run, check, and test Sigil programs.")
    commands = parser.add_subparsers(dest="command", metavar="<command>", required=True)

    run = commands.add_parser("run", help="Compile a file and run it")
    _add_build_options(run)
    run.add_argument("--verbose", action="store_true", help="Print tokens, AST, analyzer result, and LLVM IR")
    run.add_argument("file", type=Path, help="Program to run")
    run.add_argument("program_args", nargs=REMAINDER, help="Arguments passed to the program")

    build = commands.add_parser("build", help="Compile a file to a native executable")
    _add_build_options(build)
    build.add_argument("--verbose", action="store_true", help="Print tokens, AST, analyzer result, and LLVM IR")
    build.add_argument("file", type=Path, help="Program to compile")

    check = commands.add_parser("check", help="Stop after semantic analysis; write nothing")
    check.add_argument("--format", choices=["text", "json"], default="text", help="Diagnostic output format")
    check.add_argument("file", type=Path, help="Program to check")

    test = commands.add_parser("test", help="Run the tests of a file or of every test file under a directory")
    _add_build_options(test)
    test.add_argument("--filter", help="Run only the tests whose name contains this text")
    test.add_argument("--no-capture", action="store_true", help="Show the output of passing tests")
    test.add_argument("file", type=Path, help="Test file or directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] not in COMMANDS and arguments[0].lower().endswith(".sl"):
        arguments = ["run", *arguments]
    args = _parser().parse_args(arguments)

    from src import main as compiler

    if args.command == "test":
        from src.test_runner import run_tests

        return run_tests(
            args.file,
            args.build_dir,
            name_filter=args.filter,
            capture=not args.no_capture,
            optimize=args.optimize,
            link=link_options(args),
        )
    pipeline = Namespace(
        file=args.file,
        run=args.command == "run",
        check=args.command == "check",
        format=getattr(args, "format", "text"),
        optimize=getattr(args, "optimize", False),
        verbose=getattr(args, "verbose", False),
        build_dir=getattr(args, "build_dir", Path("build")),
        link_lib=getattr(args, "link_lib", []),
        link_search=getattr(args, "link_search", []),
        link_arg=getattr(args, "link_arg", []),
    )
    # A script runs as long as it needs; only `sigilc --run` keeps its time limit.
    return compiler.run_pipeline(pipeline, program_args=getattr(args, "program_args", []), run_timeout=None)
