"""Built-in test runner behind `sigilc --test <file-or-directory>`.

Each source file compiles once, in test mode, into one native binary whose
main runs the test selected by its first argument. The runner starts that
binary once per test, so a trap or abort in one test cannot stop the others.
"""

from __future__ import annotations

import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from src import diagnostics
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.cli.project import find_project, source_files
from src.cli.toolchain import LinkOptions
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph, read_module_bytes
from src.packages import load_packages
from src.parser import ASTType, Parser
from src.parser.schema import ParserError

# A top-level `test` followed by a string literal starts a test declaration.
TEST_DECLARATION_LINE = re.compile(r"^test\s+'", re.MULTILINE)
TEST_TIMEOUT = 60


@dataclass(slots=True)
class TestBinary:
    source: Path
    executable: Path
    names: list[str]


@dataclass(slots=True)
class Failure:
    name: str
    source: Path
    stdout: str
    stderr: str
    status: str


def discover(target: Path) -> list[Path]:
    """Return the file itself, or every `*_test.sl` file and every file with a test declaration under a directory."""
    if not target.is_dir() or target.is_symlink():
        return [target]
    return [
        path
        for path in source_files(target)
        if path.name.endswith("_test.sl") or TEST_DECLARATION_LINE.search(path.read_bytes().decode("utf-8", "replace"))
    ]


def _validate_source(path: Path) -> str | None:
    if path.suffix.lower() != ".sl":
        return "Input file must have a .sl extension."
    if not path.exists():
        return f"File '{path}' not found."
    if path.is_symlink():
        return f"refusing to follow symlink '{path}'."
    if not path.is_file():
        return f"File '{path}' is not a regular file."
    return None


def _display(path: Path) -> str:
    """Name a source by its path from the working directory, or by its absolute path outside it."""
    absolute = path.absolute()
    return absolute.relative_to(Path.cwd()).as_posix() if absolute.is_relative_to(Path.cwd()) else str(absolute)


def _build(path: Path, base: Path, build_dir_arg: Path, *, optimize: bool, link: LinkOptions) -> TestBinary | None:
    """Compile one file in test mode; print its diagnostics and return None when it does not compile."""
    from src import main

    display = _display(path)
    source_dir = path.parent.resolve()
    source_path = source_dir / path.name
    try:
        source_bytes = read_module_bytes(source_dir, source_path, main.MAX_INPUT_BYTES)
        source = source_bytes.decode("utf-8")
    except OverflowError:
        print(f"Error: input file exceeds the {main.MAX_INPUT_BYTES}-byte size limit.", file=sys.stderr)
        return None
    except (OSError, UnicodeError) as error:
        print(f"Error reading file '{path}': {error}", file=sys.stderr)
        return None
    errors: list[BaseException] = []
    try:
        lines = source.splitlines()
        ast = Parser(Lexer(filename=display, lines=lines).tokenize(), lines).parse()
        project = find_project(source_path)
        root = project.root if project is not None else None
        graph = load_module_graph(
            source_path,
            ast,
            main.MAX_INPUT_BYTES,
            entry_size=len(source_bytes),
            root=root,
            entry_filename=display,
            packages=load_packages(source_path, project, source),
        )
        analyses = analyze_module_graph(graph)
    except* (SemanticError, TypeMismatchError, ParserError, SyntaxError) as group:
        errors.extend(group.exceptions)
    if errors:
        sys.stderr.write(diagnostics.render_text(errors, file=display, source=source))
        return None
    names = [str(node.value) for node in analyses[graph.root_name]["body"] if node.type == ASTType.TEST_DECLARATION]

    from src.codegen.base import CodegenError

    try:
        llvm_ir = compile_module_graph(graph, analyses, test_mode=True)
    except (CodegenError, RuntimeError) as error:
        print(f"Error: LLVM code generation failed: {error}", file=sys.stderr)
        return None
    except Exception as error:
        # Any other exception is a compiler bug: report it as a diagnostic, not a traceback.
        print(f"Error: internal compiler error in code generation: {error!r}", file=sys.stderr)
        return None
    build_dir = build_dir_arg if build_dir_arg.is_absolute() else source_dir / build_dir_arg
    if build_dir.is_symlink():
        print(f"Error: refusing to operate on symlinked build dir '{build_dir}'.", file=sys.stderr)
        return None
    build_dir = build_dir.resolve(strict=False)
    # Every source shares an absolute build folder, so each source folder gets its own subfolder there.
    artifact_dir = build_dir / path.parent.relative_to(base) if build_dir_arg.is_absolute() else build_dir
    artifact_dir.mkdir(parents=True, exist_ok=True)
    if artifact_dir.resolve() != artifact_dir:
        print(f"Error: refusing to operate on symlinked build dir '{artifact_dir}'.", file=sys.stderr)
        return None
    stem = f"{path.stem}.test"
    artifacts = [artifact_dir / f"{stem}{suffix}" for suffix in (".ll", "_opt.ll", ".o", "")]
    for artifact in artifacts:
        if artifact.is_symlink():
            print(f"Error: refusing to overwrite symlinked artifact '{artifact}'.", file=sys.stderr)
            return None
        artifact.unlink(missing_ok=True)
    ll_path, opt_path, obj_path, executable = artifacts
    ll_path.write_text(llvm_ir)
    if optimize:
        main.run_command(["opt", "-O3", "-S", str(ll_path), "-o", str(opt_path)], timeout=120)
        ll_path = opt_path
    main.run_command(["llc", str(ll_path), "-filetype=obj", "-o", str(obj_path)], timeout=60)
    uses_generators = any(module.get("uses_generators") for module in analyses.values())
    if not main.link_program(obj_path, executable, build_dir, link, generators=uses_generators):
        return None
    return TestBinary(path, executable, names)


def _describe_status(returncode: int) -> str:
    if returncode < 0:
        try:
            return f"killed by signal {signal.Signals(-returncode).name}"
        except ValueError:
            return f"killed by signal {-returncode}"
    return f"exit status {returncode}"


def _run_one(binary: TestBinary, index: int, *, capture: bool) -> Failure | None:
    name = binary.names[index]
    try:
        result = subprocess.run(
            [str(binary.executable), str(index)], capture_output=capture, text=True, timeout=TEST_TIMEOUT
        )
    except subprocess.TimeoutExpired as expired:
        stdout, stderr = (
            (output.decode(errors="replace") if isinstance(output, bytes) else output or "")
            for output in (expired.stdout, expired.stderr)
        )
        return Failure(name, binary.source, stdout, stderr, f"timed out after {TEST_TIMEOUT}s")
    if result.returncode == 0:
        return None
    return Failure(name, binary.source, result.stdout or "", result.stderr or "", _describe_status(result.returncode))


def _report(failure: Failure) -> None:
    print(f"\n---- {failure.name} ({failure.source}) ----")
    for label, text in (("stdout", failure.stdout), ("stderr", failure.stderr)):
        if text:
            print(f"--- {label} ---")
            print(text, end="" if text.endswith("\n") else "\n")
    print(failure.status)


def run_tests(
    target: Path,
    build_dir: Path,
    *,
    name_filter: str | None,
    capture: bool,
    optimize: bool,
    link: LinkOptions = LinkOptions(),
) -> int:
    """Compile every test file first, then run each selected test; return 0 only when all of them pass."""
    sources = discover(target)
    for source in sources:
        if (problem := _validate_source(source)) is not None:
            print(f"Error: {problem}", file=sys.stderr)
            return 1
    base = target if target.is_dir() else target.parent
    binaries = []
    for source in sources:
        binary = _build(source, base, build_dir, optimize=optimize, link=link)
        if binary is None:
            return 1
        binaries.append(binary)
    passed = 0
    failures: list[Failure] = []
    for binary in binaries:
        selected = [index for index, name in enumerate(binary.names) if name_filter is None or name_filter in name]
        print(f"running {len(selected)} test{'' if len(selected) == 1 else 's'} from {binary.source}", flush=True)
        for index in selected:
            failure = _run_one(binary, index, capture=capture)
            print(f"test {binary.names[index]} ... {'ok' if failure is None else 'FAILED'}", flush=True)
            if failure is None:
                passed += 1
            else:
                failures.append(failure)
    if failures:
        print("\nfailures:")
        for failure in failures:
            _report(failure)
    print(f"\n{passed} passed, {len(failures)} failed")
    return 0 if not failures else 1


__all__ = ["discover", "run_tests"]
