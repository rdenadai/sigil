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


def _example_cases() -> list[pytest.param]:
    cases: list[pytest.param] = []
    for path in sorted(EXAMPLES_DIR.rglob("*.sl")):
        rel = path.relative_to(EXAMPLES_DIR)
        case_id = str(rel)
        name = path.name
        if name in RESERVED_FEATURES:
            feature = RESERVED_FEATURES[name]
            cases.append(
                pytest.param(
                    path,
                    id=case_id,
                    marks=pytest.mark.xfail(
                        strict=True,
                        reason=f"reserved: {feature}",
                    ),
                )
            )
        elif name in SEMANTIC_FAILURES:
            cases.append(
                pytest.param(
                    path,
                    id=case_id,
                    marks=pytest.mark.xfail(
                        strict=True,
                        reason=f"semantic: {SEMANTIC_FAILURES[name]}",
                    ),
                )
            )
        elif name in CODEGEN_FAILURES:
            cases.append(
                pytest.param(
                    path,
                    id=case_id,
                    marks=pytest.mark.xfail(
                        strict=True,
                        reason=f"codegen: {CODEGEN_FAILURES[name]}",
                    ),
                )
            )
        else:
            cases.append(pytest.param(path, id=case_id))
    return cases


@pytest.mark.parametrize("path", _example_cases())
def test_example_compiles_to_verified_llvm(path: Path) -> None:
    src = path.read_text(encoding="utf-8").splitlines()
    ast = Parser(Lexer(filename=str(path), lines=src).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    llvm_ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(llvm_ir).verify()
