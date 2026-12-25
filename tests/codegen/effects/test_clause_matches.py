"""Matches, and values of `resume` inside them, in handler clauses.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from textwrap import dedent, indent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


SOURCE = """
effect Ask:
    fn next(key: string) -> string:
        ...

class Log:
    lines: list[string] = []
    fn add(self, line: string) -> Result[None, string]:
        self.lines.append(line)
        return Ok(None)

fn parse(text: string) -> Result[string, string]:
    return text == 'z' ? Err(text) : Ok(text)

fn find(text: string) -> Option[string]:
    return text

fn work() -> Result[string, string] & {Ask}:
    return Ok(perform Ask.next('k'))

fn run(log: Log) -> Result[string, string]:
    return handle work():
        effect Ask.next(key):
BODY
"""
ARMS = "\n    Ok(text) => print(text)\n    Err(error) => print(error)"


@pytest.mark.parametrize(
    "body",
    [
        f"match parse(key):{ARMS}\nreturn resume key",
        f"let result: Result[string, string] = resume key\nmatch result:{ARMS}\nreturn resume key",
        f"match (resume key):{ARMS}\nreturn resume key",
        "match find(key):\n    None => print('none')\n    text => print('some')\nreturn resume key",
        f"if key == 'a':\n    match parse(key):{indent(ARMS, '    ')}\nreturn resume key",
        "let text: string = ''\nmatch parse(key):\n    Ok(value) => text := value\n    Err(error) => text := error\n"
        "return resume text",
        "return match parse(key):\n    Ok(text) => resume text\n    Err(error) => abort Err(error)",
        "let last: Result[string, string] = Err('')\nmatch parse(key):\n    Ok(text) => last := resume text\n"
        "    Err(error) => last := resume error\nreturn last",
        "let last: Result[string, string] = match key:\n    'a' => resume 'b'\n    _ => resume key\nreturn last",
        "match parse(key):\n    Ok(text) => resume text\n    Err(error) => resume error\nreturn resume key",
        f"for item in [key, 'b']:\n    match parse(item):{indent(ARMS, '    ')}\n"
        f"    let result: Result[string, string] = resume item\n    match result:{indent(ARMS, '    ')}\n"
        "return resume key",
        "for result in [resume key, resume 'b']:\n    print(result == Ok('b'))\nreturn resume key",
        "let _ = log.add(key)\nreturn resume key",
        "try:\n    print(try parse(key))\ncatch error:\n    print(error)\nreturn resume key",
        "for item in [key, 'b']:\n    try:\n        print(try parse(item))\n    catch:\n        print('caught')\n"
        "    resume item\nreturn resume key",
        "`{key}`\nreturn resume key",
        "return key == 'a' ? (resume key) : (abort Err(key))",
    ],
)
def test_clause_statement_lowers(body: str) -> None:
    source = dedent(SOURCE).replace("BODY", indent(body, " " * 12))
    tokens = Lexer("clause.sl", source.splitlines()).tokenize()
    ir_text = CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()

    assert ".sigil.effect.clause." in ir_text
