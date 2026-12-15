"""Allocation failure handling for CPS dispatch."""

import re

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_iterative_handler_aborts_when_pending_release_allocation_fails() -> None:
    # docs/examples/04-expert/20-effects.sl: iterative handler dispatch allocates pending releases.
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            return resume 1
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    runners = [str(function) for function in module.functions if ".sigil.effect.run." in function.name]
    runner = next(function for function in runners if "call i8* @malloc" in function)
    assert re.search(
        r"(%\S+) = call i8\* @malloc\([^\n]+\)\n"
        r"\s*(%\S+) = icmp eq i8\* \1, null\n"
        r"\s*br i1 \2, label %([\w.]+), label %([\w.]+).*?"
        r"^\3:(?:(?!^[\w.]+:).)*?\n\s*call void @abort\(\)\n\s*unreachable",
        runner,
        re.MULTILINE | re.DOTALL,
    )


def test_iterative_handler_rejects_indirect_calls_inside_pure_function() -> None:
    # docs/examples/04-expert/20-effects.sl: unknown call targets do not use iterative dispatch.
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn identity(value: int32) -> int32:
    return value

fn apply(callback: Callable[int32, int32], value: int32) -> int32:
    return callback(value)

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.pick()
    return apply(identity, value)

fn main() -> None:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            return resume 1
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    llvm_ir = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
    binding.parse_assembly(llvm_ir).verify()
    assert "effect.pending.releases" not in llvm_ir
