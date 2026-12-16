"""LLVM IR size of handler clauses with several suspending branches."""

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
