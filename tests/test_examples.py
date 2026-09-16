"""Parse every example under docs/examples.

Examples 01-14 must parse. Examples 15-25 are documented as `reserved`
or `parser-ready` and are marked xfail until the parser supports them.
"""

from pathlib import Path

import pytest

from src.lexer.lexer import Lexer
from src.parser.parser import Parser
from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator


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
        else:
            cases.append(pytest.param(path, id=case_id))
    return cases


@pytest.mark.parametrize("path", _example_cases())
def test_example_parses(path: Path) -> None:
    src = path.read_text(encoding="utf-8").splitlines()
    Parser(Lexer(filename=str(path), lines=src).tokenize()).parse()


def test_protocol_example_analyzes_and_generates() -> None:
    path = EXAMPLES_DIR / "03-advanced/16-protocols.sl"
    src = path.read_text(encoding="utf-8").splitlines()
    ast = Parser(Lexer(filename=str(path), lines=src).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    CodeGenerator(analysis).generate()
