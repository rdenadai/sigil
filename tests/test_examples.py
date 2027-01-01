"""Validate every example under docs/examples through LLVM verification.

Examples with known parser, semantic, or codegen gaps are marked strict xfail
until their documented features are supported by the full compiler pipeline.
"""

from pathlib import Path

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.cli.project import find_project
from src.codegen.base import CodegenError
from src.comptime.runner import Runner
from src.lexer.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.packages import load_packages
from src.parser.parser import Parser
from src.parser.schema import ParserError

EXAMPLES_DIR = Path("docs/examples")
MODULE_SUPPORT_FILES = {
    "02-intermediate/app/math.sl",
    "02-intermediate/21-packages/vendor/text/banner.sl",
    "02-intermediate/21-packages/vendor/text/frame.sl",
    "02-intermediate/21b-workspace/libs/text/title.sl",
    "04-expert/34-web-service/pages.sl",
    "04-expert/34-web-service/router.sl",
    "04-expert/34-web-service/store.sl",
}

# Map example paths to the reserved tokens currently rejected by the parser.
RESERVED_FEATURES: dict[str, set[str]] = {
    "04-expert/22-regions-and-defer.sl": {"REGION", "DEFER", "ERRDEFER"},
    "04-expert/24-hot-reload.sl": {"LIVE", "RELOADABLE"},
    "04-expert/25-macros.sl": {"MACRO", "QUOTE"},
}

# Examples with syntax that only the compiler written in Sigil reads: `A | B` in a type (SEP-119) and
# `assert value matches pattern` and `@parametrize`, `@given` and `@case` (SEP-122). The native tests run these programs.
NATIVE_SYNTAX = {"02-intermediate/20-tests.sl", "02-intermediate/20c-table-tests.sl", "03-advanced/15j-union-syntax.sl"}

# Examples of features that only the compiler written in Sigil has. The native tests run these programs.
NATIVE_FEATURES = {
    "01-basics/08b-collection-builtins.sl": "collection built-ins of the Sigil compiler",
    "02-intermediate/24f-byte-matrices.sl": "byte matrices of the Sigil compiler",
}

# Map example paths to reasons for known gaps after parsing.
SEMANTIC_FAILURES: dict[str, str] = {
    **NATIVE_FEATURES,
    # SEP-123 is in the native compiler only; tests/frontend/test_native_injection.py runs both.
    "02-intermediate/42-injection.sl": "the reference compiler has no `@inject`",
    "04-expert/21q-async-injection.sl": "the reference compiler has no `@inject`",
}

# Each reason quotes the CodegenError message the example must stop with.
CODEGEN_FAILURES: dict[str, str] = {}


class _ExpectedExampleFailure(Exception):
    """The classified failure occurred inside its own pipeline stage."""


def _example_cases(stage: str) -> list[pytest.param]:
    failures_by_stage = {
        "parse": {
            **dict.fromkeys(RESERVED_FEATURES, "reserved syntax"),
            **dict.fromkeys(NATIVE_SYNTAX, "union bar syntax of the Sigil compiler"),
        },
        "semantic": SEMANTIC_FAILURES,
        "codegen": CODEGEN_FAILURES,
    }
    stages = list(failures_by_stage)
    earlier_stages = stages[: stages.index(stage)]
    cases: list[pytest.param] = []
    for path in sorted(EXAMPLES_DIR.rglob("*.sl")):
        case_id = path.relative_to(EXAMPLES_DIR).as_posix()
        if case_id in MODULE_SUPPORT_FILES or any(case_id in failures_by_stage[earlier] for earlier in earlier_stages):
            continue
        failure = failures_by_stage[stage].get(case_id)
        mark = (
            pytest.mark.xfail(strict=True, raises=_ExpectedExampleFailure, reason=f"{path} ({stage}): {failure}")
            if failure is not None
            else ()
        )
        cases.append(pytest.param(path, id=case_id, marks=mark))
    return cases


def _rejects_reserved_token(error: BaseException, tokens: set[str]) -> bool:
    return (
        isinstance(error, ParserError)
        and (error.message == "Unexpected token in expression" or " is reserved" in error.message)
        and error.type in tokens
    )


def _is_macro_recovery_error(error: BaseException) -> bool:
    if not isinstance(error, ParserError):
        return False
    # Recovery parses the body of a rejected macro as ordinary syntax.
    return (error.message, error.type, error.value) in (
        ("Only '$value' is supported in literal declarations", "IDENTIFIER", "condition"),
        ("Only '$value' is supported in literal declarations", "IDENTIFIER", "name"),
        ("Expected a new line after the statement but got 'n'", "IDENTIFIER", "n"),
    )


def _parse_example(path: Path, reserved_tokens: set[str] | None = None, native_syntax: bool = False):
    src = path.read_text(encoding="utf-8").splitlines()
    parser = Parser(Lexer(filename=str(path), lines=src).tokenize())
    try:
        return parser.parse()
    except ExceptionGroup as errors:
        if native_syntax and all(isinstance(error, ParserError) for error in errors.exceptions):
            raise _ExpectedExampleFailure from errors
        if reserved_tokens and any(_rejects_reserved_token(error, reserved_tokens) for error in errors.exceptions):
            if all(
                _rejects_reserved_token(error, reserved_tokens)
                or ("MACRO" in reserved_tokens and _is_macro_recovery_error(error))
                for error in errors.exceptions
            ):
                raise _ExpectedExampleFailure from errors
        raise


def _example_graph(path: Path):
    # A project example resolves imports from its sigil.toml folder and its path dependencies.
    project = find_project(path)
    root = project.root if project is not None else None
    packages = load_packages(path.resolve(), project, path.read_text(encoding="utf-8"))
    return load_module_graph(path, _parse_example(path), root=root, packages=packages)


@pytest.mark.parametrize("path", _example_cases(stage="parse"))
def test_example_parses(path: Path) -> None:
    case_id = path.relative_to(EXAMPLES_DIR).as_posix()
    _parse_example(path, RESERVED_FEATURES.get(case_id), case_id in NATIVE_SYNTAX)


@pytest.mark.parametrize("path", _example_cases(stage="semantic"))
def test_example_analyzes(path: Path) -> None:
    try:
        analyze_module_graph(_example_graph(path))
    except (SemanticError, ExceptionGroup) as errors:
        if path.relative_to(EXAMPLES_DIR).as_posix() in SEMANTIC_FAILURES and (
            isinstance(errors, SemanticError) or errors.split(SemanticError)[1] is None
        ):
            raise _ExpectedExampleFailure from errors
        raise


@pytest.mark.parametrize("path", _example_cases(stage="codegen"))
def test_example_compiles_to_verified_llvm(path: Path, comptime_folder: Path) -> None:
    graph = _example_graph(path)
    analyses = analyze_module_graph(graph, Runner(comptime_folder, check=False))
    try:
        llvm_ir = compile_module_graph(graph, analyses)
    except CodegenError as error:
        expected = CODEGEN_FAILURES.get(path.relative_to(EXAMPLES_DIR).as_posix())
        if expected is not None and expected in str(error):
            raise _ExpectedExampleFailure from error
        raise
    binding.parse_assembly(llvm_ir).verify()


@pytest.mark.parametrize("path", _example_cases(stage="codegen"))
def test_a_second_analysis_changes_nothing_in_an_example(
    path: Path, monkeypatch: pytest.MonkeyPatch, comptime_folder: Path
) -> None:
    """A module whose effects grow is analyzed again, from the tree as it was parsed."""

    def compiled() -> str:
        graph = _example_graph(path)
        return compile_module_graph(graph, analyze_module_graph(graph, Runner(comptime_folder, check=False)))

    try:
        once = compiled()
    except CodegenError as error:
        raise _ExpectedExampleFailure from error
    grown = SemanticAnalyzer._grown_effects
    monkeypatch.setattr(SemanticAnalyzer, "_grown_effects", lambda self: {**grown(self), ("forced",): frozenset()})
    assert compiled() == once


def test_example_failure_marks_are_scoped_to_pipeline_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    reserved = "04-expert/25-macros.sl"
    semantic_gap = "01-basics/02-variables.sl"
    codegen_gap = "02-intermediate/08-collections.sl"
    monkeypatch.setitem(SEMANTIC_FAILURES, semantic_gap, "test semantic gap")
    monkeypatch.setitem(CODEGEN_FAILURES, codegen_gap, "test codegen gap")

    parse_cases = {case.id: case for case in _example_cases(stage="parse")}
    semantic_cases = {case.id: case for case in _example_cases(stage="semantic")}
    codegen_cases = {case.id: case for case in _example_cases(stage="codegen")}

    for cases, case_id in [(parse_cases, reserved), (semantic_cases, semantic_gap), (codegen_cases, codegen_gap)]:
        (mark,) = cases[case_id].marks
        assert mark.name == "xfail"
        assert mark.kwargs["strict"] is True
        assert mark.kwargs["raises"] is _ExpectedExampleFailure

    assert not parse_cases[semantic_gap].marks
    assert not parse_cases[codegen_gap].marks
    assert not semantic_cases[codegen_gap].marks
    assert reserved not in semantic_cases
    assert reserved not in codegen_cases
    assert semantic_gap not in codegen_cases
    assert "02-intermediate/app/math.sl" not in parse_cases
