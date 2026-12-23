"""Code that the check accepts and the effect lowering does not; docs/examples/04-expert/20-effects.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import Parser


DECLARATIONS = """effect Ask:
    fn next(k: string) -> string:
        ...
fn parse(t: string) -> Result[string, string]:
    return Ok(t)
fn find(k: string) -> Option[string]:
    return k
"""
MAIN = """fn main() -> None:
    let r: Result[string, string] = handle work('k'):
        effect Ask.next(k):
"""


@pytest.mark.parametrize(
    ("body", "clause", "line"),
    [
        pytest.param("let a: string = find(k) ?? `x{perform Ask.next(k)}`", "return resume k", 10, id="coalesce"),
        pytest.param(
            "k := perform Ask.next(k)",
            "for x in ['a']:\n                try:\n                    print(try parse(x))\n"
            "                catch e:\n                    continue\n            return resume k",
            13,
            id="clause",
        ),
    ],
)
def test_the_error_names_the_line(body: str, clause: str, line: int) -> None:
    source = (
        f"{DECLARATIONS}fn work(k: string) -> Result[string, string] & {{Ask}}:\n    print(k)\n    {body}\n"
        f"    return Ok(k)\n{MAIN}            {clause}\n"
    )
    analysis = SemanticAnalyzer(Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()).analyze()
    with pytest.raises(CodegenError, match=f"^Continuation lowering .* at line {line};"):
        CodeGenerator(analysis).generate()
