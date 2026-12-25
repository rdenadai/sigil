"""Statements that `finally` accepts in a function with effects.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


SOURCE = """
effect Ask:
    fn next() -> int32:
        ...

class File:
    name: string
    fn new(name: string) -> File:
        self.name = name
        return self
    fn me(self) -> File:
        return self
    fn close(self) -> string:
        return self.name
    fn sync(self) -> Result[int32, string]:
        return Err(self.name)

const LIMIT: int32 = 7
let shared: File = File('shared')

fn work(file: File, held: Option[File], files: list[File]) -> Result[int32, string] & {Ask}:
    try:
        return Ok(perform Ask.next())
    finally:
        BODY
"""


@pytest.mark.parametrize(
    "body",
    [
        "file.close()",
        "file.me().close()",
        "let _ = file.sync()",
        "held?.close()",
        "File('new').close()",
        "shared.close()",
        "print(LIMIT)",
        "`closed {file.close()}`",
        "1 + 2",
        "let (count, name) = (1, file.close())\n        print(name)",
        "try:\n            print(try file.sync())\n        catch error:\n            print(error)",
        "try:\n            print(try file.sync())\n        catch:\n            file.close()",
    ],
)
def test_finally_statement_lowers_to_frame_cleanup(body: str) -> None:
    tokens = Lexer("cleanup.sl", dedent(SOURCE).replace("BODY", body).splitlines()).tokenize()
    ir_text = CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()

    assert 'define private void @".sigil.effect.finally.' in ir_text
