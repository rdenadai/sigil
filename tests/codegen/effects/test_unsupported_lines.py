"""Code that the check accepts and the effect lowering does not; docs/examples/04-expert/20-effects.sl."""

from dataclasses import replace

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FunctionType
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import Parser
from src.parser.schema import ASTNode


SOURCE = """effect Ask:
    fn next(k: string) -> string:
        ...
fn work(k: string) -> string & {Ask}:
    print(k)
    assert k != ''
    return perform Ask.next(k)
fn main() -> None:
    let r: string = handle work('k'):
        effect Ask.next(k):
            print(k)
            assert k != ''
            return resume k
"""


@pytest.mark.parametrize(("function", "line"), [("work", 6), ("clause", 9)])
def test_the_error_names_the_line(monkeypatch: pytest.MonkeyPatch, function: str, line: int) -> None:
    # The forms that SEP-022 lists as not lowered fail earlier, so reject the `assert` of one function.
    checked = CodeGenerator._cps_sequence_supported

    def supported(self: CodeGenerator, statements: list, names: set, **options: object) -> bool:
        clause = any(".sigil.effect.request" in name for name in names)
        if clause == (function == "clause"):
            self._cps_checked_statement = statements[1]
            return False
        return checked(self, statements, names, **options)

    monkeypatch.setattr(CodeGenerator, "_cps_sequence_supported", supported)
    analysis = SemanticAnalyzer(Parser(Lexer("main.sl", SOURCE.splitlines()).tokenize()).parse()).analyze()
    with pytest.raises(CodegenError, match=f"^Continuation lowering .* at line {line};"):
        CodeGenerator(analysis).generate()


@pytest.mark.parametrize("form", ["try resume k", "try parse(perform Ask.next(k))"])
def test_a_composed_computation_cannot_leave_its_function(form: str) -> None:
    # The computation runs in a function of its own, which cannot resume or end the function around the handle.
    source = f"""effect Ask:
    fn next(k: string) -> string:
        ...
fn parse(k: string) -> Result[string, string]:
    return Ok(k)
fn work(k: string) -> string & {{Ask}}:
    return perform Ask.next(k)
fn main() -> None:
    let r: Result[string, string] = handle parse(work('k')):
        effect Ask.next(k):
            let v: string = handle work({form}):
                effect Ask.next(z) => resume z
            return Ok(v)
"""
    analysis = SemanticAnalyzer(Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()).analyze()
    with pytest.raises(CodegenError, match="'(try|resume)' inside a composed computation of a handle at line 11;"):
        CodeGenerator(analysis).generate()


@pytest.mark.parametrize("body", ["perform Ask.next(k)", "inner(k)", "T().get(k)"])
def test_an_effect_that_a_function_does_not_declare_is_an_error(monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    # The callers of a function pass on only its declared effects: any other request would stop the program.
    source = f"""effect Ask:
    fn next(k: string) -> string:
        ...
fn work(k: string) -> string & {{Ask}}:
    return {body}
fn inner(k: string) -> string & {{Ask}}:
    return perform Ask.next(k)
class T:
    fn get(self, k: string) -> string & {{Ask}}:
        return perform Ask.next(k)
fn main() -> None:
    let r: string = handle work('k'):
        effect Ask.next(k) => resume k
"""
    entered = CodeGenerator._emit_sequence_cps_entry

    def undeclared(self: CodeGenerator, node: ASTNode, function: object, signature: FunctionType, *offset: int) -> bool:
        if node.value.name == "work":
            signature = replace(signature, effects=frozenset())
        return entered(self, node, function, signature, *offset)

    monkeypatch.setattr(CodeGenerator, "_emit_sequence_cps_entry", undeclared)
    analysis = SemanticAnalyzer(Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()).analyze()
    with pytest.raises(CodegenError, match="does not support the effect Ask here at line 5;"):
        CodeGenerator(analysis).generate()
