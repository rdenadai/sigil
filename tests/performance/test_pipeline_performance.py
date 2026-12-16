from __future__ import annotations

from copy import deepcopy
import cProfile
from pathlib import Path
import shutil
import subprocess
import sys
import re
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


@pytest.mark.performance
@pytest.mark.parametrize("capture", ["none", "string", "list"])
@pytest.mark.parametrize("work", ["none", "print", "assign", "between", "binding", "break"])
@pytest.mark.parametrize("named", [False, True])
def test_sequential_handler_suspending_loops_ir_growth(capture: str, work: str, named: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: each continuation is emitted once.
    def ir_size(count: int) -> int:
        parameter = {"none": "", "string": "text: string", "list": "text: list[int32]"}[capture]
        declaration = {
            "none": "",
            "string": "            let label: string = 'value'\n",
            "list": "            let label: list[int32] = [1]\n",
        }[capture]
        if work == "assign":
            declaration += "            let total: int32 = 0\n"
        if named:
            declaration += "".join(f"            let span{index} = 0..2\n" for index in range(count))
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            f"    fn next({parameter}) -> int32:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            + declaration
            + "".join(
                f"            for item{index} in {'span' + str(index) if named else '0..2'}:\n"
                f"                let value{index} = perform Choice.next({'label' if capture != 'none' else ''})\n"
                + (
                    f"                print(value{index})\n"
                    if work == "print"
                    else f"                total := total + value{index}\n"
                    if work == "assign"
                    else "                break\n"
                    if work == "break"
                    else ""
                )
                + (
                    "            print(99)\n"
                    if work == "between"
                    else f"            let extra{index}: int32 = {index}\n"
                    if work == "binding"
                    else ""
                )
                for index in range(count)
            )
            + (
                f"            return resume extra{count - 1}\n"
                if work == "binding"
                else "            return resume 1\n"
            )
            + "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            f"        effect Choice.next({'text' if capture != 'none' else ''}) => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(4) < 3 * ir_size(2)


@pytest.mark.performance
def test_sequential_suspending_range_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            + "".join(f"    for item{index} in 0..=2:\n        perform Choice.pick()\n" for index in range(count))
            + "    return 0\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose():\n"
            "        effect Choice.pick() => resume 1\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
def test_handler_match_guard_capture_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            "            match 1:\n"
            + "".join(
                f"                {index} if perform Choice.guard() => print({index})\n" for index in range(count)
            )
            + "                _ => print(0)\n"
            "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(64) < 3 * ir_size(32)


@pytest.mark.performance
@pytest.mark.parametrize("alternating", [False, True])
def test_handler_effectful_short_circuit_guard_ir_growth(alternating: bool) -> None:
    def ir_size(count: int) -> int:
        guard = "perform Choice.guard()"
        for index in range(1, count):
            operator = "or" if alternating and index % 2 else "and"
            guard = f"perform Choice.guard() {operator} ({guard})"
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            "            match 1:\n"
            f"                1 if {guard} => print(1)\n"
            "                _ => print(0)\n"
            "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
def test_sequential_handler_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            + "".join(
                "            match 1:\n"
                "                1 if perform Choice.guard() => print(1)\n"
                "                _ => print(0)\n"
                for _ in range(count)
            )
            + "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
@pytest.mark.parametrize("extra_locals", [False, True])
def test_sequential_cps_match_guards_share_suffix(extra_locals: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: both outcomes continue after each match.
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose(value: int32) -> int32 & {Choice}:\n"
            + "".join(
                (f"    let unused{i} = value + {i}\n" if extra_locals else "")
                + "    match value:\n        1 if perform Choice.guard() => print(1)\n        _ => print(0)\n"
                for i in range(count)
            )
            + "    return value\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(1):\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(8) < 3 * ir_size(4)
    small = ir_size(16)
    assert ir_size(32) < 3 * small
    assert ir_size(512) < 40 * small


@pytest.mark.performance
def test_handler_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            "            match 1:\n"
            + "".join(
                f"                {index} if perform Choice.guard() => print({index})\n" for index in range(count)
            )
            + "                _ => print(0)\n"
            "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
def test_effectful_intermediate_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> bool:\n"
            "        ...\n\n"
            "fn identity(value: int32) -> int32:\n"
            "    return value\n\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return identity(match 1:\n"
            + "".join(f"        {index} if perform Choice.pick() => {index}\n" for index in range(count))
            + "        _ => 9\n"
            "    )\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose():\n"
            "        effect Choice.pick() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
def test_nested_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn identity(value: bool) -> bool:\n"
            "    return value\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:\n"
            "    return match 1:\n"
            + "".join(
                f"        {index} if identity(enabled and (value?.add(perform Choice.pick()) ?? 0) > 0) => {index}\n"
                for index in range(count)
            )
            + "        _ => 9\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    baseline = ir_size(0)
    assert ir_size(9) - baseline < 4 * (ir_size(3) - baseline)


@pytest.mark.performance
def test_effectful_match_statement_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:\n"
            "    match 1:\n"
            + "".join(
                f"        {index} if enabled and (value?.add(perform Choice.pick()) ?? 0) > 0 => print({index})\n"
                for index in range(count)
            )
            + "        _ => print(9)\n"
            "    return 9\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    baseline = ir_size(0)
    assert ir_size(9) - baseline < 4 * (ir_size(3) - baseline)


@pytest.mark.performance
def test_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:\n"
            "    return match 1:\n"
            + "".join(
                f"        {index} if enabled and (value?.add(perform Choice.pick()) ?? 0) > 0 => {index}\n"
                for index in range(count)
            )
            + "        _ => 9\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    baseline = ir_size(0)
    assert ir_size(9) - baseline < 4 * (ir_size(3) - baseline)


@pytest.mark.performance
def test_nested_effectful_short_circuit_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn identity(value: bool) -> bool:\n"
            "    return value\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:\n"
            + "".join(
                f"    let result{i} = identity(enabled and (value?.add(perform Choice.pick()) ?? 0) > 0)\n"
                for i in range(count)
            )
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: bool = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
def test_effectful_short_circuit_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box]) -> bool & {Choice}:\n"
            + "".join(
                f"    let result{i} = (value?.add(perform Choice.pick()) ?? 0) > 0 and "
                "(value?.add(perform Choice.pick()) ?? 0) > 0\n"
                for i in range(count)
            )
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: bool = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
@pytest.mark.parametrize("context", ["function", "module", "cps"])
def test_long_coalesce_expression_compiles(context: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: ?? associates to the right.
    chain = "value ?? " * 1200 + "7"
    if context == "module":
        source = f"let value: Option[int32] = None\nlet result = {chain}\nfn main() -> None:\n    print(result)\n"
    elif context == "cps":
        source = (
            "effect Choice:\n    fn pick() -> int32:\n        ...\n"
            "fn select(value: Option[int32]) -> int32 & {Choice}:\n"
            f"    let picked = perform Choice.pick()\n    return {chain}\n"
        )
    else:
        source = f"fn select(value: Option[int32]) -> int32:\n    return {chain}\n"
    analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
    if context == "module":
        generator = CodeGenerator(analysis, module_name="example", module_initializers=("example",))
    else:
        generator = CodeGenerator(analysis)
    output = generator.generate()
    assert output.count("phi  i32") == 1200


@pytest.mark.performance
def test_effectful_coalesce_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "fn choose(value: Option[int32]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value ?? perform Choice.pick()\n" for i in range(count))
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
def test_effectful_coalesce_chain_ir_growth() -> None:
    # docs/examples/04-expert/20-effects.sl: continuations carry only live locals.
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "fn choose(value: Option[int32]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value ?? perform Choice.pick()\n" for i in range(count))
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    small = ir_size(16)
    assert ir_size(32) < 3 * small
    assert ir_size(512) < 40 * small


@pytest.mark.performance
def test_effectful_optional_method_binding_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value?.add(...(perform Choice.pick(),))\n" for i in range(count))
            + "    return result0 ?? 0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(32) < 3 * ir_size(16)


@pytest.mark.performance
def test_effectful_optional_defaults_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32 = perform Choice.pick()) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value?.add()\n" for i in range(count))
            + "    return result0 ?? 0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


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
def test_codegen_medium_program_work_budget(medium_ast: dict[str, Any]) -> None:
    analysis = SemanticAnalyzer(deepcopy(medium_ast)).analyze()
    with cProfile.Profile() as profile:
        ir_text = CodeGenerator(analysis).generate()

    assert "target triple" in ir_text
    # Allow roughly 25% headroom over 208,443 calls; pipeline tests measure wall time.
    calls = sum(entry.callcount for entry in profile.getstats())
    assert calls < 260_000, f"codegen made {calls:,} calls, expected fewer than 260,000"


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
