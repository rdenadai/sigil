from __future__ import annotations

from copy import deepcopy
from time import perf_counter
from typing import Any

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.lexer.token import Token
from src.parser import Parser


MEDIUM_DECLARATIONS = 500
LARGE_DECLARATIONS = 2_000


def make_program(n: int) -> str:
    lines = ["fn main() -> None:"]
    lines.extend(f"    let x{i}: int32 = {i}" for i in range(n))
    return "\n".join(lines)


def lex_source(source: str) -> list[Token]:
    return Lexer(filename="performance.sl", lines=source.splitlines()).tokenize()


def parse_tokens(tokens: list[Token]) -> dict[str, Any]:
    return Parser(tokens).parse()


def assert_under(seconds: float, limit: float, stage: str) -> None:
    assert seconds < limit, f"{stage} took {seconds:.3f}s, expected < {limit:.3f}s"


@pytest.fixture(scope="module")
def medium_source() -> str:
    return make_program(MEDIUM_DECLARATIONS)


@pytest.fixture(scope="module")
def medium_tokens(medium_source: str) -> list[Token]:
    return lex_source(medium_source)


@pytest.fixture(scope="module")
def medium_ast(medium_tokens: list[Token]) -> dict[str, Any]:
    return parse_tokens(medium_tokens)


@pytest.mark.performance
def test_lexer_medium_program_performance(medium_source: str) -> None:
    start = perf_counter()
    tokens = lex_source(medium_source)
    elapsed = perf_counter() - start

    assert tokens
    assert_under(elapsed, 0.25, "lexer")


@pytest.mark.performance
def test_parser_medium_program_performance(medium_tokens: list[Token]) -> None:
    start = perf_counter()
    ast = parse_tokens(medium_tokens)
    elapsed = perf_counter() - start

    assert ast["body"]
    assert_under(elapsed, 0.35, "parser")


@pytest.mark.performance
def test_analyzer_medium_program_performance(medium_ast: dict[str, Any]) -> None:
    ast = deepcopy(medium_ast)

    start = perf_counter()
    result = SemanticAnalyzer(ast).analyze()
    elapsed = perf_counter() - start

    assert result["body"]
    assert_under(elapsed, 0.35, "analyzer")


@pytest.mark.performance
def test_codegen_medium_program_performance(medium_ast: dict[str, Any]) -> None:
    analysis = SemanticAnalyzer(deepcopy(medium_ast)).analyze()
    start = perf_counter()
    ir_text = CodeGenerator(analysis).generate()
    elapsed = perf_counter() - start

    assert "target triple" in ir_text
    assert_under(elapsed, 0.05, "codegen")


@pytest.mark.performance
def test_full_pipeline_medium_program_performance(medium_source: str) -> None:
    start = perf_counter()
    tokens = lex_source(medium_source)
    ast = parse_tokens(tokens)
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = CodeGenerator(analysis).generate()
    elapsed = perf_counter() - start

    assert "target triple" in ir_text
    assert_under(elapsed, 1.0, "full pipeline")


@pytest.mark.performance
@pytest.mark.slow
def test_full_pipeline_large_program_performance() -> None:
    start = perf_counter()
    tokens = lex_source(make_program(LARGE_DECLARATIONS))
    ast = parse_tokens(tokens)
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = CodeGenerator(analysis).generate()
    elapsed = perf_counter() - start

    assert "target triple" in ir_text
    assert_under(elapsed, 4.0, "large full pipeline")
