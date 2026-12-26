"""Built-in test runner behind `sigilc --test <file-or-directory>`.

Each source file compiles once, in test mode, into one native binary whose
main runs the test selected by its first argument. The runner starts that
binary once per test, so a trap or abort in one test cannot stop the others.
With `--format=json`, stdout holds only one `sigilc.tests/1` envelope.
"""

from __future__ import annotations

import io
import json
import re
import secrets
import shlex
import signal
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any, TextIO

from src import diagnostics
from src.build_files import BuildFiles
from src.build_cache import BuildCache, CachedBuild, cache_key
from src.analyzer.generated_source import using_source_parser
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.cli.project import display_path, find_project, source_files
from src.cli.proofs import chosen_solver
from src.cli.sanitizers import instrument_addresses, missing_sanitizers
from src.cli.toolchain import LinkOptions
from src.comptime.runner import Runner
from src.frontend.process import NativeFrontend, NativeFrontendError
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph, read_module_bytes
from src.packages import load_packages
from src.parser import ASTType, Parser
from src.parser.schema import ParserError
from src.properties import CASE_SECONDS, DEFAULT_CASES, PropertyReport, PropertySettings, run_property

# A top-level `test` followed by a string literal starts a test declaration.
TEST_DECLARATION_LINE = re.compile(r"^test\s+'", re.MULTILINE)
TEST_TIMEOUT = 60
# What the runtime writes when it could not look for unreachable objects; see testing/objects.c.
GAVE_UP = re.compile(r"^note: the search for objects that nothing can reach gave up: .*$", re.MULTILINE)
SCHEMA_VERSION = "sigilc.tests/1"


@dataclass(slots=True)
class TestBinary:
    source: Path
    executable: Path
    names: list[str]
    display: str
    # The tests with parameters, by index.
    properties: frozenset[int]
    # The folder of this build, where no other build replaces the executable before it runs.
    files: BuildFiles
    # Arguments with which a property may fail, by the index of the test: the solver found them with `--verify`.
    suggested: dict[int, list[list[int]]] = field(default_factory=dict)


@dataclass(slots=True)
class Outcome:
    name: str
    binary: TestBinary
    # The process exit status, negative for a signal like subprocess; None when the test timed out.
    exit: int | None
    stdout: str
    stderr: str
    status: str
    # A property has cases, and can fail with exit status 0 when a case ends the program early.
    report: PropertyReport | None = None
    failed_case: bool = False

    @property
    def passed(self) -> bool:
        return self.exit == 0 and not self.failed_case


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
    # A missing directory reaches here as itself, so check existence before the extension.
    if not path.exists():
        return f"No such file or directory: '{path}'."
    if path.suffix.lower() != ".sl":
        return "Input file must have a .sl extension."
    if path.is_symlink():
        return f"refusing to follow symlink '{path}'."
    if not path.is_file():
        return f"File '{path}' is not a regular file."
    return None


def _build(
    path: Path,
    base: Path,
    build_dir_arg: Path,
    *,
    optimize: bool,
    link: LinkOptions,
    found: list[dict[str, Any]] | None = None,
    verify: bool = False,
    sanitize: bool = False,
) -> TestBinary | None:
    """Compile one file in test mode; report its diagnostics and return None when it does not compile.

    Diagnostics go to `found` as v1 diagnostic objects when it is given, and to stderr as text otherwise.
    """
    from src import main

    display = display_path(path)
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
    build_dir = build_dir_arg if build_dir_arg.is_absolute() else source_dir / build_dir_arg
    build_cache = BuildCache(build_dir)
    errors: list[BaseException] = []
    paths: dict[str, Path] = {}
    cached: CachedBuild | None = None
    frontend = NativeFrontend.configured()
    try:
        if frontend is None:
            lines = source.splitlines()
            ast = Parser(Lexer(filename=display, lines=lines).tokenize(), lines).parse()
        else:
            ast = frontend.parse_dependency(source_path, source_bytes, display)
        project = find_project(source_path)
        root = project.root if project is not None else None
        packages = load_packages(source_path, project, source)
        graph = load_module_graph(
            source_path,
            ast,
            main.MAX_INPUT_BYTES,
            entry_size=len(source_bytes),
            entry_digest=sha256(source_bytes).hexdigest(),
            root=root,
            entry_filename=display,
            display=display_path,
            packages=packages,
            paths_by_name=paths,
            parse_dependency=frontend.parse_dependency if frontend is not None else None,
        )
        key = cache_key(graph, optimize=optimize, sanitize=sanitize, test_mode=True) if frontend is None else None
        cached = None if verify else build_cache.load(key)
        if frontend is not None:
            with using_source_parser(frontend.parse_generated):
                analyses = frontend.analyze(graph, check=False)
        elif cached is None:
            analyses = analyze_module_graph(graph, Runner(build_dir, check=False, optimize=optimize), optimize=optimize)
    except* (SemanticError, TypeMismatchError, ParserError, SyntaxError, NativeFrontendError) as group:
        errors.extend(group.exceptions)
    suggested: dict[int, list[list[int]]] = {}
    if verify and not errors:
        from src.verification import SolverError, refuted_tests, solver_finding

        try:
            suggested = refuted_tests(graph, analyses, chosen_solver(project))
        except SolverError as error:
            errors.append(solver_finding(error))
    if errors:
        if found is not None:
            found.extend(diagnostics.build_diagnostics(errors, display))
        else:
            sys.stderr.write(diagnostics.render_text(errors, file=display, source=source, paths=paths))
        return None
    tests = [node for node in graph.modules[graph.root_name].ast["body"] if node.type == ASTType.TEST_DECLARATION]
    names = [str(node.value) for node in tests]
    properties = frozenset(index for index, node in enumerate(tests) if node.children[0].value.params)

    from src.codegen.base import CodegenError

    try:
        with using_source_parser(frontend.parse_generated) if frontend is not None else nullcontext():
            llvm_ir = compile_module_graph(graph, analyses, test_mode=True, drops_unused=True) if cached is None else ""
    except (CodegenError, RuntimeError) as error:
        print(f"Error: LLVM code generation failed: {error}", file=sys.stderr)
        return None
    except Exception as error:
        # Any other exception is a compiler bug: report it as a diagnostic, not a traceback.
        print(f"Error: internal compiler error in code generation: {error!r}", file=sys.stderr)
        return None
    if build_dir.is_symlink():
        print(f"Error: refusing to operate on symlinked build dir '{build_dir}'.", file=sys.stderr)
        return None
    build_dir = build_dir.resolve(strict=False)
    # Every source shares an absolute build folder, so each source folder gets its own subfolder there.
    artifact_dir = build_dir / path.parent.relative_to(base) if build_dir_arg.is_absolute() else build_dir
    stem = f"{path.stem}.test"
    names_written = [f"{stem}{suffix}" for suffix in (".ll", "_opt.ll", ".o", "")]
    try:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        if artifact_dir.resolve() != artifact_dir:
            print(f"Error: refusing to operate on symlinked build dir '{artifact_dir}'.", file=sys.stderr)
            return None
        for name in names_written:
            if (artifact_dir / name).is_symlink():
                print(f"Error: refusing to overwrite symlinked artifact '{artifact_dir / name}'.", file=sys.stderr)
                return None
            (artifact_dir / name).unlink(missing_ok=True)
        files = BuildFiles(artifact_dir)
    except (FileExistsError, NotADirectoryError) as error:
        # A script named `build` beside the source, or an executable named like a source folder, is in the way.
        print(f"Error: build dir '{error.filename}' is not a directory; pass --build-dir", file=sys.stderr)
        return None
    except OSError as error:
        print(f"Error: cannot write to build dir '{artifact_dir}': {error.strerror}", file=sys.stderr)
        return None
    ll_path, opt_path, obj_path, executable = (files.private / name for name in names_written)
    built = False
    try:
        if cached is None:
            ll_path.write_text(llvm_ir)
            if optimize:
                main.run_command(["opt", "-O3", "-S", str(ll_path), "-o", str(opt_path)])
            compiled = opt_path if optimize else ll_path
            if sanitize:
                instrument_addresses(compiled, obj_path, main.run_command)
            else:
                main.run_command(["llc", str(compiled), "-filetype=obj", "-o", str(obj_path)])
            parts = main.runtime_link_options(analyses, graph.root_name, llvm_ir, test_mode=True, optimize=optimize)
            build_cache.save(key, ll_path, opt_path, obj_path, parts)
        else:
            cached.write(ll_path, opt_path, obj_path)
            parts = cached.runtime_parts
        built = main.link_program(obj_path, executable, build_dir, link, parts, sanitize=sanitize)
    finally:
        files.publish(names_written, keep=stem)
        if not built:
            files.remove()
    return TestBinary(path, executable, names, display, properties, files, suggested) if built else None


def _describe_status(returncode: int) -> str:
    if returncode < 0:
        try:
            return f"killed by signal {signal.Signals(-returncode).name}"
        except ValueError:
            return f"killed by signal {-returncode}"
    return f"exit status {returncode}"


def _run_one(binary: TestBinary, index: int, *, capture: bool) -> Outcome:
    name = binary.names[index]
    try:
        result = subprocess.run(
            [str(binary.executable), str(index)],
            capture_output=capture,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TEST_TIMEOUT,
        )
    except subprocess.TimeoutExpired as expired:
        stdout, stderr = (
            (output.decode(errors="replace") if isinstance(output, bytes) else output or "")
            for output in (expired.stdout, expired.stderr)
        )
        return Outcome(name, binary, None, stdout, stderr, f"timed out after {TEST_TIMEOUT}s")
    status = _describe_status(result.returncode)
    return Outcome(name, binary, result.returncode, result.stdout or "", result.stderr or "", status)


def _run_cases(binary: TestBinary, index: int, settings: PropertySettings, *, capture: bool) -> Outcome:
    name = binary.names[index]
    ending, report = run_property(
        binary.executable,
        index,
        f"{binary.display}: {name}",
        settings,
        TEST_TIMEOUT,
        failures=binary.files.folder / f"{binary.executable.name}.failures.json",
        capture=capture,
        suggested=binary.suggested.get(index, ()),
    )
    if ending.exit is None:
        endless = report.counterexample is not None or report.flaky
        status = (
            f"timed out: the case takes more than {CASE_SECONDS}s" if endless else f"timed out after {TEST_TIMEOUT}s"
        )
    elif report.no_value:
        status = "could not generate valid values"
    elif ending.exit == 0 and not ending.passed:
        status = "the program ended with exit status 0 in the middle of a case"
    else:
        status = _describe_status(ending.exit)
    failed = not ending.passed
    return Outcome(name, binary, ending.exit, ending.stdout, ending.stderr, status, report, failed)


def _reproduce_command(failure: Outcome, report: PropertyReport) -> str:
    # The filter names one property; quoting keeps the shell away from its text.
    command = f"sigil test {shlex.quote(failure.binary.display)} --filter={shlex.quote(failure.name)}"
    if report.saved or report.solved:
        # The next run starts with the saved case; the old seed may not reach it after an edit of the file.
        return command
    cases = f" --cases {report.cases}" if report.cases > DEFAULT_CASES else ""
    return f"{command} --seed {report.seed}{cases}"


def _report(failure: Outcome, out: TextIO) -> None:
    print(f"\n---- {failure.name} ({failure.binary.source}) ----", file=out)
    if failure.report is not None:
        for line in failure.report.lines(_reproduce_command(failure, failure.report)):
            print(line, file=out)
    for label, text in (("stdout", failure.stdout), ("stderr", failure.stderr)):
        if text:
            print(f"--- {label} ---", file=out)
            print(text, end="" if text.endswith("\n") else "\n", file=out)
    print(failure.status, file=out)


def _emit_results(outcomes: list[Outcome], found: list[dict[str, Any]]) -> None:
    """Write the `sigilc.tests/1` envelope: one result per test that ran, and the diagnostics of a compile error."""
    results = [
        {
            "file": outcome.binary.display,
            "name": outcome.name,
            "status": "pass" if outcome.passed else "fail",
            "exit": outcome.exit,
            "stdout": outcome.stdout,
            "stderr": outcome.stderr,
            # How a failing test ended, in the words of the text report; the program's own stderr stays apart.
            "message": None if outcome.passed else outcome.status,
            **({} if outcome.report is None else {"property": outcome.report.as_json()}),
        }
        for outcome in outcomes
    ]
    sys.stdout.write(json.dumps({"schema": SCHEMA_VERSION, "results": results, "diagnostics": found}, indent=2))
    sys.stdout.write("\n")
    sys.stdout.flush()


def run_tests(
    target: Path,
    build_dir: Path,
    *,
    name_filter: str | None,
    capture: bool,
    optimize: bool,
    link: LinkOptions = LinkOptions(),
    fail_fast: bool = False,
    json_output: bool = False,
    properties: PropertySettings | None = None,
    verify: bool = False,
    sanitize: bool = False,
) -> int:
    """Compile every test file first, then run each selected test; return 0 only when all of them pass.

    `fail_fast` stops after the first failing test. `json_output` writes the `sigilc.tests/1` envelope on stdout
    instead of the text report; errors that are not diagnostics, such as a missing file, still go to stderr.
    """
    if json_output and not capture:
        print("Error: --no-capture cannot be combined with --format=json", file=sys.stderr)
        return 1
    outcomes: list[Outcome] = []
    found: list[dict[str, Any]] | None = [] if json_output else None
    # The text report goes nowhere in JSON mode, so stdout holds only the envelope.
    out: TextIO = io.StringIO() if json_output else sys.stdout
    try:
        status = _run_all(
            target,
            build_dir,
            outcomes,
            found,
            out,
            name_filter=name_filter,
            capture=capture,
            optimize=optimize,
            link=link,
            fail_fast=fail_fast,
            properties=properties or PropertySettings(secrets.randbits(64)),
            verify=verify,
            sanitize=sanitize,
        )
    except SystemExit as stopped:
        # A failed opt, llc, or link reports on stderr and exits; JSON mode still owes its envelope.
        if found is None:
            raise
        status = stopped.code if isinstance(stopped.code, int) else 1
    if found is not None:
        _emit_results(outcomes, found)
    return status


def _run_all(
    target: Path,
    build_dir: Path,
    outcomes: list[Outcome],
    found: list[dict[str, Any]] | None,
    out: TextIO,
    *,
    name_filter: str | None,
    capture: bool,
    optimize: bool,
    link: LinkOptions,
    fail_fast: bool,
    properties: PropertySettings,
    verify: bool,
    sanitize: bool,
) -> int:
    from src import main

    sources = discover(target)
    for source in sources:
        if (problem := _validate_source(source)) is not None:
            print(f"Error: {problem}", file=sys.stderr)
            return 1
    if sanitize and (problem := missing_sanitizers(main.c_compiler())) is not None:
        print(problem, file=sys.stderr)
        return 1
    base = target if target.is_dir() else target.parent
    binaries: list[TestBinary] = []
    try:
        for source in sources:
            binary = _build(
                source, base, build_dir, optimize=optimize, link=link, found=found, verify=verify, sanitize=sanitize
            )
            if binary is None:
                return 1
            binaries.append(binary)
        return _run_selected(
            binaries,
            outcomes,
            out,
            name_filter=name_filter,
            capture=capture,
            fail_fast=fail_fast,
            properties=properties,
        )
    finally:
        for binary in binaries:
            binary.files.remove()


def _run_selected(
    binaries: list[TestBinary],
    outcomes: list[Outcome],
    out: TextIO,
    *,
    name_filter: str | None,
    capture: bool,
    fail_fast: bool,
    properties: PropertySettings,
) -> int:
    """Run the selected tests of every binary and print the report; return 0 only when all of them pass."""
    stopped = False
    for binary in binaries:
        if stopped:
            break
        selected = [index for index, name in enumerate(binary.names) if name_filter is None or name_filter in name]
        count = f"{len(selected)} test{'' if len(selected) == 1 else 's'}"
        seed = f" with seed {properties.seed}" if binary.properties.intersection(selected) else ""
        print(f"running {count} from {binary.source}{seed}", file=out, flush=True)
        for index in selected:
            if index in binary.properties:
                outcome = _run_cases(binary, index, properties, capture=capture)
            else:
                outcome = _run_one(binary, index, capture=capture)
            outcomes.append(outcome)
            cases = f" ({outcome.report.cases} cases)" if outcome.passed and outcome.report is not None else ""
            print(f"test {outcome.name} ... {'ok' if outcome.passed else 'FAILED'}{cases}", file=out, flush=True)
            if outcome.passed and (note := GAVE_UP.search(outcome.stderr)):
                print(note[0], file=out, flush=True)
            stopped = fail_fast and not outcome.passed
            if stopped:
                break
    failures = [outcome for outcome in outcomes if not outcome.passed]
    if failures:
        print("\nfailures:", file=out)
        for failure in failures:
            _report(failure, out)
    print(f"\n{len(outcomes) - len(failures)} passed, {len(failures)} failed", file=out)
    return 0 if not failures else 1


__all__ = ["discover", "run_tests"]
