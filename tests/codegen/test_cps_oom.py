"""Pending resume allocation and recursion in CPS dispatch."""

import re

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_pending_resumes_use_the_aborting_frame_allocator() -> None:
    # docs/examples/04-expert/20-effects.sl: handler dispatch allocates each pending resume.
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
            let last: int32 = resume 1
            return resume last
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    handlers = {
        function.name: str(function)
        for function in module.functions
        if ".effect.run." in function.name or ".effect.resume.request." in function.name
    }
    assert not any("@malloc" in body for body in handlers.values())
    (request,) = (body for name, body in handlers.items() if ".resume.request." in name)
    assert "call i8* @sigil_effect_frame_new_owned(" in request or "call ptr @sigil_effect_frame_new_owned(" in request


@pytest.mark.parametrize(
    ("clause", "copies"),
    [("return resume 1", 0), ("let last: int32 = resume 1\n            return last", 1), ("return abort 1", 0)],
)
def test_a_last_resume_makes_no_copy(clause: str, copies: int) -> None:
    # docs/examples/04-expert/20-effects.sl
    source = f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {{Choice}}:
    return perform Choice.pick()

fn main() -> None:
    print(handle choose():
        effect Choice.pick():
            {clause})
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    ir = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
    assert len(re.findall(r"call [^\n]*@\"?sigil_effect_frame_clone_inside", ir)) == copies


def test_handler_never_reenters_itself_for_indirect_calls() -> None:
    # docs/examples/04-expert/20-effects.sl: the computation's calls do not choose the dispatch.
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
    handler = re.search(r"\.sigil\.effect\.run\.\d+", llvm_ir).group()
    assert len(re.findall(rf"{re.escape(handler)}\b", llvm_ir)) == 2  # its definition and the call in `main`
