"""Sigil compiler CLI.

Pipeline: lex -> parse -> analyze -> codegen -> LLVM tooling (opt, llc, cc).
Validates input (extension, symlink, size), manages build artifacts, and
supports --run to execute the compiled binary.
"""

import subprocess
import sys
from argparse import ArgumentParser
from pathlib import Path
from pprint import pprint

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

# Maximum accepted input file size (10 MiB)
MAX_INPUT_BYTES = 10 * 1024 * 1024


def c_compiler() -> str:
    """Returns the platform-appropriate C compiler command name."""
    if sys.platform.startswith("darwin"):
        return "clang"
    if sys.platform.startswith("win"):
        return "cl.exe"
    return "cc"


def run_command(command: list[str], capture_output: bool = True, timeout: int = 60, check: bool = True):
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


def main():
    """CLI entry point: compiles a .sl file to a native executable.

    Stages: input validation -> lex -> parse -> analyze -> LLVM IR ->
    optional opt -O3 -> llc (object) -> C compiler (link). With --run,
    executes the resulting binary. With --verbose, prints tokens, AST,
    analysis result, and IR to stdout.

    Returns:
        0 on success, 1 on validation or pipeline failure, 124 on timeout.
    """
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
    parser.add_argument("--build-dir", type=Path, default=Path("build"), help="Directory for build artifacts")
    parser.add_argument("--verbose", action="store_true", help="Print tokens, AST, analyzer result, and LLVM IR")
    args = parser.parse_args()

    input_file: Path = args.file
    if input_file.suffix.lower() != ".sl":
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

    try:
        size = input_file.stat().st_size
        if size > MAX_INPUT_BYTES:
            print(f"Error: input file is too large ({size} bytes).", file=sys.stderr)
            return 1
        source_code = input_file.read_text()
    except OSError as exc:
        print(f"Error reading file '{input_file}': {exc}", file=sys.stderr)
        return 1

    source_dir = input_file.resolve().parent
    build_dir_arg: Path = args.build_dir
    build_dir_path = build_dir_arg if build_dir_arg.is_absolute() else source_dir / build_dir_arg
    if build_dir_path.is_symlink():
        print(f"Error: refusing to operate on symlinked build dir '{build_dir_path}'.", file=sys.stderr)
        return 1

    build_dir = build_dir_path.resolve(strict=False)
    build_dir.mkdir(parents=True, exist_ok=True)
    if build_dir.is_symlink():
        print(f"Error: refusing to operate on symlinked build dir '{build_dir}'.", file=sys.stderr)
        return 1

    name = input_file.stem
    token_path = build_dir / f"{name}_tokens.txt"
    ast_path = build_dir / f"{name}_ast.txt"
    ll_path = build_dir / f"{name}.ll"
    opt_ll_path = build_dir / f"{name}_opt.ll"
    obj_path = build_dir / f"{name}.o"
    exec_path = build_dir / name

    for artifact in (token_path, ast_path, ll_path, opt_ll_path, obj_path, exec_path):
        if artifact.is_symlink():
            print(f"Error: refusing to overwrite symlinked artifact '{artifact}'.", file=sys.stderr)
            return 1
        if artifact.exists():
            artifact.unlink()

    tokens = Lexer(filename=input_file.name, lines=source_code.splitlines()).tokenize()
    if args.verbose:
        print("Tokens:")
        print("-" * 20)
        pprint(tokens)
    token_path.write_text("\n".join(map(str, tokens)))

    parser = Parser(tokens)
    parser.parse()
    ast = parser.ast
    if args.verbose:
        print("\nAST:")
        print("-" * 20)
        pprint(ast)
    ast_path.write_text(repr(ast))

    analyzer = SemanticAnalyzer(ast)
    analysis = analyzer.analyze()
    if args.verbose:
        print("\nSemantic Analysis:")
        print("-" * 20)
        pprint(analysis)

    llvm_ir = CodeGenerator(ast).generate()
    if args.verbose:
        print("\nLLVM IR:")
        print("-" * 20)
        pprint(llvm_ir)

    if not llvm_ir:
        print("Error: LLVM IR generation failed.", file=sys.stderr)
        return 1

    ll_path.write_text(llvm_ir)

    output_ll = ll_path
    if args.optimize:
        run_command(["opt", "-O3", str(ll_path), "-o", str(opt_ll_path)], timeout=120)
        output_ll = opt_ll_path

    run_command(["llc", str(output_ll), "-filetype=obj", "-o", str(obj_path)], timeout=60)
    run_command([c_compiler(), str(obj_path), "-o", str(exec_path)], timeout=60)

    if args.run:
        run_command([str(exec_path)], timeout=10, check=False)

    return 0


if __name__ == "__main__":
    sys.exit(main())
