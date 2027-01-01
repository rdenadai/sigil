from __future__ import annotations

from copy import deepcopy
from collections.abc import Iterator
import cProfile
import gc
from pathlib import Path
import shutil
import subprocess
import sys
import re
from time import process_time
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


@pytest.mark.performance
def test_parser_token_reads_grow_linearly_across_functions() -> None:
    class CountingTokens(list[Token]):
        reads = 0

        def __getitem__(self, index):
            result = super().__getitem__(index)
            self.reads += len(result) if isinstance(result, list) else 1
            return result

        def __iter__(self):
            for token in super().__iter__():
                self.reads += 1
                yield token

    def token_reads(function_count: int) -> int:
        source = "".join(f"fn f{i}():\n    if true:\n        return 1\n    return 0\n" for i in range(function_count))
        tokens = CountingTokens(lex_source(source))
        ast = parse_tokens(tokens)
        assert len(ast["body"]) == function_count
        return tokens.reads

    assert token_reads(128) < 2.5 * token_reads(64)


@pytest.mark.performance
def test_list_or_pattern_binding_ir_growth() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: select each alternative once.
    def ir_size(count: int) -> int:
        values = ", ".join("0, 1" for _ in range(count))
        left = ", ".join(f"0, value{i}" for i in range(count))
        right = ", ".join(f"1, value{i}" for i in range(count))
        source = f"""fn main() -> None:
    let values: list[int32] = [{values}]
    match values:
        [{left}] or [{right}] => print(value0)
        _ => print(0)
"""
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 3 * ir_size(8)


@pytest.mark.performance
@pytest.mark.skipif(sys.platform != "linux" or shutil.which("cc") is None, reason="Linux C toolchain required")
@pytest.mark.parametrize(("copies", "max_allocations"), [(1, 1), (64, 8)])
def test_list_extend_allocates_in_bulk(tmp_path: Path, copies: int, max_allocations: int) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: list spread copies in bulk.
    root = Path(__file__).parents[2]
    source = tmp_path / "list_extend.c"
    executable = tmp_path / "list_extend"
    source.write_text(
        """
#include "runtime_internal.h"
#include <stdio.h>
void *__real_malloc(size_t size);
static unsigned allocations;
void *__wrap_malloc(size_t size) {
    ++allocations;
    return __real_malloc(size);
}
int main(void) {
    sigil_type_ops ops = {.size = sizeof(int32_t), .alignment = _Alignof(int32_t)};
    int32_t items[256] = {0};
    sigil_list *source = sigil_list_new(&ops, items, 256);
    sigil_list *target = sigil_list_new(&ops, NULL, 0);
    if (!source || !target) return 2;
    allocations = 0;
    for (unsigned i = 0; i < COPIES; ++i) {
        if (!sigil_list_extend(target, source)) return 3;
    }
    if (sigil_list_len(target) != 256 * COPIES) return 4;
    printf("%u\\n", allocations);
    sigil_list_release(source);
    sigil_list_release(target);
    return 0;
}
"""
    )
    subprocess.run(
        [
            "cc",
            f"-DCOPIES={copies}",
            "-I",
            str(root / "src/runtime"),
            str(source),
            *(str(path) for path in sorted((root / "src/runtime").glob("*.c"))),
            "-lm",
            "-Wl,--wrap=malloc",
            "-o",
            str(executable),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    result = subprocess.run([str(executable)], check=True, capture_output=True, text=True)
    assert int(result.stdout) <= max_allocations


@pytest.mark.performance
def test_same_type_list_spread_emits_bulk_extend() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: a spread uses one bulk append.
    source = """fn copy(items: list[int32]) -> list[int32]:
    return [...items]
"""
    ir = CodeGenerator(SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()).generate()
    assert re.search(r'\bcall\b.*@"sigil_list_extend"', ir)
    assert not re.search(r'\bcall\b.*@"sigil_list_append"', ir)


@pytest.mark.performance
def test_repeated_collection_conversion_reuses_callback() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: repeated assignments share conversion code.
    source = """fn main() -> None:
    let source: list[int32] = [1]
    let target: list[float32] = [0.0]
    (target,) := (source,)
    (target,) := (source,)
    (target,) := (source,)
"""
    analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
    ir = CodeGenerator(analysis).generate()
    assert len(re.findall(r'define .*@"\.sigil\.junction\.retype\.\d+"', ir)) == 1


@pytest.mark.performance
def test_ordinary_calls_avoid_spread_contextualization() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: spread must not slow ordinary calls.
    source = "fn add(left: int32, right: int32) -> int32:\n    return left + right\nfn main() -> None:\n" + "".join(
        f"    let value{i}: int32 = add({i}, {i})\n" for i in range(100)
    )
    analyzer = SemanticAnalyzer(parse_tokens(lex_source(source)))
    profile = cProfile.Profile()
    profile.runcall(analyzer.analyze)
    calls = sum(
        entry.callcount
        for entry in profile.getstats()
        if getattr(entry.code, "co_name", None) == "_contextualize_spread_literals"
    )
    assert calls == 0


@pytest.mark.performance
def test_nested_method_spreads_traverse_arguments_once() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: nested spread arities don't require argument traversal.
    expression = "(1, 2)"
    for _ in range(12):
        expression = f"provider.pair(...{expression})"
    source = f"""class Provider:
    pub fn pair(self, left: int32, right: int32) -> tuple[int32, int32]:
        return (left, right)
fn run(provider: Provider) -> tuple[int32, int32]:
    return {expression}
"""
    analyzer = SemanticAnalyzer(parse_tokens(lex_source(source)))
    profile = cProfile.Profile()
    profile.runcall(analyzer.analyze)
    visits = sum(
        entry.callcount for entry in profile.getstats() if getattr(entry.code, "co_name", None) == "expression_calls"
    )
    assert 0 < visits < 500


@pytest.fixture(autouse=True)
def collected_tests_outside_gc() -> Iterator[None]:
    """Keep the thousands of collected tests out of garbage collections, which the time limits would include."""
    gc.freeze()
    yield
    gc.unfreeze()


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
    start = process_time()
    tokens = lex_source(medium_source)
    elapsed = process_time() - start

    assert tokens
    assert_under(elapsed, 0.25, "lexer")


@pytest.mark.performance
def test_parser_medium_program_performance(medium_tokens: list[Token]) -> None:
    start = process_time()
    ast = parse_tokens(medium_tokens)
    elapsed = process_time() - start

    assert ast["body"]
    assert_under(elapsed, 0.35, "parser")


@pytest.mark.performance
def test_analyzer_medium_program_performance(medium_ast: dict[str, Any]) -> None:
    ast = deepcopy(medium_ast)

    start = process_time()
    result = SemanticAnalyzer(ast).analyze()
    elapsed = process_time() - start

    assert result["body"]
    assert_under(elapsed, 0.35, "analyzer")


@pytest.mark.performance
def test_codegen_medium_program_work_budget(medium_ast: dict[str, Any]) -> None:
    analysis = SemanticAnalyzer(deepcopy(medium_ast)).analyze()
    with cProfile.Profile() as profile:
        ir_text = CodeGenerator(analysis).generate()

    assert "target triple" in ir_text
    # Allow roughly 25% headroom over 208,443 calls; pipeline tests measure processor time.
    calls = sum(entry.callcount for entry in profile.getstats())
    assert calls < 260_000, f"codegen made {calls:,} calls, expected fewer than 260,000"


@pytest.mark.performance
def test_single_module_lowering_medium_program_performance(medium_source: str) -> None:
    start = process_time()
    tokens = lex_source(medium_source)
    ast = parse_tokens(tokens)
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = CodeGenerator(analysis).generate()
    elapsed = process_time() - start

    assert "target triple" in ir_text
    assert_under(elapsed, 1.0, "lex through single-module lowering")


@pytest.mark.performance
@pytest.mark.slow
def test_single_module_lowering_large_program_performance() -> None:
    start = process_time()
    tokens = lex_source(make_program(LARGE_DECLARATIONS))
    ast = parse_tokens(tokens)
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = CodeGenerator(analysis).generate()
    elapsed = process_time() - start

    assert "target triple" in ir_text
    assert_under(elapsed, 4.0, "lex through single-module lowering")
