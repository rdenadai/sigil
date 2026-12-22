"""LLVM IR size of handler clauses with several suspending branches."""

import time

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

pytestmark = pytest.mark.performance

SOURCE = """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flag: bool) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 1
BODY
            return resume value

fn main() -> None:
    let result: int32 = handle route(true):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
"""


def _ir_size(branches: int, name: str) -> int:
    body = "\n".join(
        f"            if flag:\n"
        f"                let {name.format(index)}: int32 = perform Choice.second()\n"
        f"                print({name.format(index)})"
        for index in range(branches)
    )
    tokens = Lexer("clause.sl", SOURCE.replace("BODY", body).splitlines()).tokenize()
    return len(CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate())


@pytest.mark.parametrize("name", ["item{}", "value"], ids=["distinct", "shadowing"])
def test_consecutive_suspending_branches_do_not_multiply_ir(name: str) -> None:
    # Emitting the suffix once per arm doubled the IR for every branch.
    assert _ir_size(8, name) < 4 * _ir_size(4, name)


MATCH_SOURCE = """effect Ask:
    fn note(text: string) -> int32:
        ...

effect Outer:
    fn word() -> string:
        ...

fn describe() -> string & {Ask}:
    let first: int32 = perform Ask.note('abc')
    return `{first}`

fn route() -> string & {Outer}:
    let total: string = handle describe():
        effect Ask.note(text):
BODY
    return total

fn main() -> None:
    let result: string = handle route():
        effect Outer.word() => resume `w`
    print(result)
"""


def _match_cost(matches: int) -> tuple[int, float]:
    body = "\n".join(
        f"            let label{index}: string = match len(text) + {index}:\n"
        f"                3 => perform Outer.word()\n"
        f"                4 => `four`\n"
        f"                _ => `other`"
        for index in range(matches)
    )
    body += "\n            return resume int32(" + " + ".join(f"len(label{index})" for index in range(matches)) + ")"
    started = time.perf_counter()
    tokens = Lexer("clause.sl", MATCH_SOURCE.replace("BODY", body).splitlines()).tokenize()
    size = len(CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate())
    return size, time.perf_counter() - started


def test_consecutive_match_values_grow_linearly() -> None:
    # Running the rest of the block in every arm of a match value tripled the IR for every match.
    small_size, small_time = _match_cost(4)
    large_size, large_time = _match_cost(8)
    assert large_size < 4 * small_size
    assert large_time < 6 * small_time + 1.0
