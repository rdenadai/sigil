"""`try` expressions beside a `perform`, with and without a `catch` around them.

Coverage program: docs/examples/04-expert/20b-effects-result-catch.sl.
"""

import re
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

fn parse(text: string) -> Result[string, string]:
    return text == 'z' ? Err(text) : Ok(text)

fn size(text: string) -> Result[int32, string]:
    return text == 'z' ? Err(text) : Ok(7)

fn recover(error: string) -> string:
    return error

fn join(left: string, right: string) -> string:
    return `{left}{right}`

fn work(tag: string, tags: list[string]) -> Result[string, string] & {Ask}:
    let out: string = ''
BODY
"""

BODIES = [
    "out := try handle work(tag, tags):\n    effect Ask.next(key) => resume key\nperform Ask.next(out)",
    "out := join(perform Ask.next('k'), try parse(tag))",
    "out := join(try parse(tag), perform Ask.next('k'))",
    "let total: int32 = (try size(perform Ask.next('k'))) + (try size(tag))\nout := `{total}`",
    "out := `{perform Ask.next(tag)}{try parse(tag)}`",
    "let pair: tuple[string, string] = (perform Ask.next('k'), try parse(tag))",
    "tags.append(try parse(perform Ask.next(tag)))",
    "perform Ask.next(try parse(tag))",
    "out := perform Ask.next('k')\nif tag == 'a':\n    out := try parse(tag)",
    "out := perform Ask.next('k')\nif (try size(tag)) > 3:\n    print(out)",
    "for item in tags:\n    out := join(try parse(item), perform Ask.next(item))",
    "out := perform Ask.next('k')\nloop (try size(out)) > 7:\n    out := try parse(out)",
    "match (perform Ask.next('k')):\n    'a' => print(try parse(tag))\n    _ => print(tag)",
    "out := tag == 'a' ? (try parse(tag)) : (perform Ask.next('k'))",
]


def _generate(body: str) -> str:
    source = dedent(SOURCE).replace("BODY", indent(f"{body}\nreturn Ok(out)", "    "))
    tokens = Lexer("try.sl", source.splitlines()).tokenize()
    return CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()


@pytest.mark.parametrize("body", BODIES)
def test_try_beside_a_perform_lowers_to_continuations(body: str) -> None:
    assert "work.effect." in _generate(body)


@pytest.mark.parametrize("body", BODIES)
def test_protected_try_beside_a_perform_reaches_the_catch_function(body: str) -> None:
    caught = _generate(f"try:\n{indent(body, '    ')}\ncatch error:\n    out := recover(error)")

    # The clause is emitted once, in a function of its own that every failed `try` calls.
    assert len(re.findall(r'call .*@"sigil__recover"', caught)) == 1


def test_sequential_catches_grow_linearly() -> None:
    def size(count: int) -> int:
        block = (
            "try:\n    out := join(try parse(tag), perform Ask.next(try parse(out)))\ncatch error:\n    out := error"
        )
        return len(_generate("\n".join([block] * count)))

    assert size(8) < 5 * size(2)
