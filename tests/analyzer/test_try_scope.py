"""The `try`, `catch` and `finally` blocks each have a scope of their own, as every other block does."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

HEADER = """record Pair:
    left: int32
    right: int32

effect Ask:
    fn ask() -> int32:
        ...

fn parse(text: string) -> Result[string, string]:
    return Err('no')

"""


def errors(body: str) -> list[tuple[str | None, str]]:
    source = f"{HEADER}fn work() -> Result[string, string] & {{Ask}}:\n{body}    return Ok('end')\n"
    ast = Parser(Lexer("scope.sl", source.splitlines()).tokenize()).parse()
    try:
        SemanticAnalyzer(ast).analyze()
    except SemanticExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]
    return []


@pytest.mark.parametrize(
    ("declaration", "name"),
    [
        pytest.param("let s = try parse('p')", "s", id="result"),
        pytest.param("let s = perform Ask.ask()", "s", id="effect"),
        pytest.param("const s = 1", "s", id="const"),
        pytest.param("let (s, other) = (1, 2)", "s", id="tuple"),
        pytest.param("let Pair { left: s, right } = Pair { left: 1, right: 2 }", "right", id="record"),
        pytest.param("fn s() -> int32:\n            return 1", "s", id="function"),
    ],
)
@pytest.mark.parametrize("place", ["catch", "finally", "after"])
def test_a_name_of_a_try_block_ends_with_the_block(declaration: str, name: str, place: str) -> None:
    # docs/examples/03-advanced/17-result-and-try.sl
    uses = {key: f"print({name})" if key == place else "print('x')" for key in ("catch", "finally", "after")}
    body = f"""    try:
        {declaration}
        let last = try parse('q')
    catch e:
        {uses["catch"]}
    finally:
        {uses["finally"]}
    {uses["after"]}
"""
    assert errors(body) == [("E0361", f"Undefined variable '{name}'")]


def test_the_names_of_catch_and_finally_end_with_their_blocks() -> None:
    body = """    try:
        let a = try parse('p')
    catch e:
        let caught = e
    finally:
        let closed = 1
    print(caught)
    print(closed)
    print(e)
"""
    assert [text for _, text in errors(body)] == [
        "Undefined variable 'caught'",
        "Undefined variable 'closed'",
        "Undefined variable 'e'",
    ]


def test_a_block_can_hide_and_a_later_statement_can_reuse_a_name() -> None:
    body = """    let k = 'outer'
    try:
        let k = 1
        let n = k + 1
        print(try parse(`{n}`))
    catch e:
        let k = 2.5
        print(k * 2.0)
    finally:
        let k = true
        print(not k)
    let n = k.trim()
    print(n)
"""
    assert errors(body) == []


def test_errors_keep_the_source_name_of_a_hiding_local() -> None:
    body = """    let k = 'outer'
    try:
        let k = 1
        let k = 2
    finally:
        const k = 1
        k := 2
"""
    assert errors(body) == [
        ("E0360", "Variable 'k' already declared in this scope"),
        ("E0366", "Cannot assign to constant variable 'k'"),
    ]
