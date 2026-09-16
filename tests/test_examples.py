"""Validate every example under docs/examples through LLVM verification.

Examples with known parser, semantic, or codegen gaps are marked strict xfail
until their documented features are supported by the full compiler pipeline.
"""

from pathlib import Path

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer.lexer import Lexer
from src.parser.parser import Parser

EXAMPLES_DIR = Path("docs/examples")

# Reserved keywords: parser rejects the feature. xfail until promoted.
RESERVED_FEATURES: dict[str, str] = {
    "15-records.sl": "records",
    "17-result-and-try.sl": "result/try",
    "18-junctions.sl": "junctions",
    "19-custom-numeric-literals.sl": "custom numeric literals",
    "20-effects.sl": "algebraic effects",
    "21-async-await-yield.sl": "async/await/yield",
    "22-regions-and-defer.sl": "regions and defer",
    "23-linear-types.sl": "linear and affine types",
    "24-hot-reload.sl": "hot reload",
    "25-macros.sl": "macros",
}

# Known gaps after parsing. Strict xfail keeps each exception explicit and
# turns into a CI failure when an example starts passing unexpectedly.
SEMANTIC_FAILURES: dict[str, str] = {
    "08-collections.sl": "tuple ellipsis assignment",
    "09-ranges.sl": "range semantic analysis",
    "13-decorators.sl": "decorator semantic analysis",
    "14-match.sl": "match semantic analysis",
    "16-protocols.sl": "protocol semantic analysis",
}

CODEGEN_FAILURES: dict[str, str] = {
    "02-variables.sl": "constant declarations",
    "03-primitive-types.sl": "character literal codegen",
    "04-operators.sl": "unary expression codegen",
    "05-strings-and-interpolation.sl": "string template codegen",
    "06-control-flow.sl": "loop codegen",
    "11-classes.sl": "void class method codegen",
    "12-modules-and-imports.sl": "module identifier codegen",
}


def _failure_for_stage(name: str, stage: str) -> tuple[str, str] | None:
    if name in RESERVED_FEATURES:
        return "reserved", RESERVED_FEATURES[name]
    if stage in {"semantic", "codegen"} and name in SEMANTIC_FAILURES:
        return "semantic", SEMANTIC_FAILURES[name]
    if stage == "codegen" and name in CODEGEN_FAILURES:
        return "codegen", CODEGEN_FAILURES[name]
    return None


def _example_cases(stage: str) -> list[pytest.param]:
    cases: list[pytest.param] = []
    for path in sorted(EXAMPLES_DIR.rglob("*.sl")):
        case_id = str(path.relative_to(EXAMPLES_DIR))
        failure = _failure_for_stage(path.name, stage)
        mark = pytest.mark.xfail(strict=True, reason=f"{failure[0]}: {failure[1]}") if failure else ()
        cases.append(pytest.param(path, id=case_id, marks=mark))
    return cases


def _parse_example(path: Path):
    src = path.read_text(encoding="utf-8").splitlines()
    return Parser(Lexer(filename=str(path), lines=src).tokenize()).parse()


@pytest.mark.parametrize("path", _example_cases(stage="parse"))
def test_example_parses(path: Path) -> None:
    _parse_example(path)


@pytest.mark.parametrize("path", _example_cases(stage="semantic"))
def test_example_analyzes(path: Path) -> None:
    SemanticAnalyzer(_parse_example(path)).analyze()


@pytest.mark.parametrize("path", _example_cases(stage="codegen"))
def test_example_compiles_to_verified_llvm(path: Path) -> None:
    analysis = SemanticAnalyzer(_parse_example(path)).analyze()
    llvm_ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(llvm_ir).verify()


def test_example_failure_marks_are_scoped_to_pipeline_stage() -> None:
    parse_cases = {case.id: case for case in _example_cases(stage="parse")}
    semantic_cases = {case.id: case for case in _example_cases(stage="semantic")}
    codegen_cases = {case.id: case for case in _example_cases(stage="codegen")}

    assert not parse_cases["01-basics/02-variables.sl"].marks
    assert semantic_cases["02-intermediate/08-collections.sl"].marks
    assert codegen_cases["01-basics/02-variables.sl"].marks
