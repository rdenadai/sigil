"""Narrowing of an Option after a test for None, for docs/examples/01-basics/03b-optional-values.sl."""

from textwrap import dedent, indent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

CLASS = """class Folder:
    pub name: string = ''
    pub size: int32 = 0
    pub next: Option[Folder] = None

"""


def analyze(body: str, parameters: str, result: str) -> None:
    source = f"{CLASS}fn f({parameters}) -> {result}:\n{indent(dedent(body).strip(), '    ')}\n"
    SemanticAnalyzer(Parser(Lexer("narrow.sl", source.splitlines()).tokenize()).parse()).analyze()


def errors(body: str, parameters: str, result: str) -> str:
    with pytest.raises(ExceptionGroup) as found:
        analyze(body, parameters, result)
    return "\n".join(f"{item} {item.help}" for item in found.value.exceptions)


@pytest.mark.parametrize(
    "body",
    [
        "if x is None:\n    return 0\nreturn x.size",
        "if x == None:\n    return 0\nreturn x.size",
        "if None == x:\n    return 0\nreturn x.size",
        "if not (x is not None):\n    return 0\nreturn x.size",
        "if x is not None:\n    return x.size\nreturn 0",
        "if None != x:\n    return x.size\nreturn 0",
        "if x is None:\n    print(1)\nelse:\n    return x.size\nreturn 0",
        "if x is None:\n    print(1)\nelse if x.size > 1:\n    return x.size\nreturn 0",
        "return x is not None ? x.size : 0",
        "return x is None ? 0 : x.size",
        "if x is not None and x.size > 1:\n    return x.size\nreturn 0",
        "return match n:\n    1 if x is not None => x.size\n    _ => 0",
        "return match n:\n    1 if not (x is None) and n is not None => x.size + n\n    _ => 0",
        "return match x:\n    y if y is not None => y.size\n    _ => 0",
        "match n:\n    1 if x is not None => print(x.name)\n    _ => print(1)\nreturn 0",
        "if x is None or x.size > 1:\n    return 0\nreturn 1",
        "if x is None or n is None:\n    return 0\nreturn x.size + n",
        "assert x is not None\nreturn x.size",
        "let at = x\nloop at is not None:\n    print(at.name)\n    at := at.next\nreturn 0",
        "let at = x\nloop at is None:\n    at := Folder()\nreturn at.size",
        "for _ in 0..3:\n    if x is None:\n        continue\n    print(x.name)\nreturn 0",
        "loop:\n    if x is None:\n        break\n    return x.size\nreturn 0",
        "if x is None:\n    return 0\nlet later = lambda => x.size\nreturn later()",
    ],
)
def test_the_name_is_the_value(body: str) -> None:
    analyze(body, "x: Option[Folder], n: Option[int32]", "int32")


@pytest.mark.parametrize(
    "body",
    [
        "return x ?? 3",
        "return x is None ? 1 : 2",
        "return x == None ? 1 : 2",
        "if x is int32:\n    return x\nreturn 0",
        "return match x:\n    None => 1\n    n: int32 => n",
        "return match x:\n    n: int32 => n\n    _ => 1",
        "let y: Option[int32] = x\nreturn y ?? 1",
        "let all_of: list[Option[int64]] = [x, None]\nreturn 0",
        "return x == other ? 1 : 0",
    ],
)
def test_what_reads_an_option_still_takes_the_name(body: str) -> None:
    analyze(f"if x is None:\n    return 0\n{body}", "x: Option[int32], other: Option[int32]", "int32")


@pytest.mark.parametrize(
    "body",
    [
        "if x is None:\n    return x.size\nreturn 0",
        "if x is None:\n    print(1)\nreturn x.size",
        "return match n:\n    1 if x is None => x.size\n    _ => 0",
        "return match n:\n    1 if x is not None or n > 1 => x.size\n    _ => 0",
        "return match n:\n    1 if x is not None => 1\n    _ => x.size",
        "match n:\n    1 if x is not None => print(1)\n    _ => print(2)\nreturn x.size",
        "if x is None or true:\n    return 0\nelse:\n    return 1\nreturn x is None and x.size > 1 ? 1 : 0",
        "let y = x\nif y is not None:\n    y := None\n    return y.size\nreturn 0",
        "let y = x\nif y is not None:\n    loop true:\n        print(y.size)\n        y := None\nreturn 0",
    ],
)
def test_the_name_stays_an_option(body: str) -> None:
    assert "Type 'Option[Folder]' has no members" in errors(body, "x: Option[Folder], n: int32", "int32")


def test_a_field_does_not_narrow() -> None:
    body = "if x.next is None:\n    return 0\nreturn x.next.size"
    assert "Type 'Option[Folder]' has no members" in errors(body, "x: Folder", "int32")


def test_each_test_takes_one_option_off() -> None:
    body = "if x is None or x is None:\n    return 0\nreturn x"
    analyze(body, "x: Option[Option[int32]]", "int32")


def test_a_new_name_has_the_type_of_the_value() -> None:
    found = errors("if x is None:\n    return\nlet y = x\ny := None", "x: Option[int32]", "None")
    assert "Cannot assign none to int32" in found
    assert "declare the place as Option[int32]" in found


def test_an_option_of_none_and_a_json_keep_their_types() -> None:
    analyze("if x is None:\n    return x\nlet y: Option[None] = x\nreturn y", "x: Option[None]", "Option[None]")


@pytest.mark.parametrize(
    "body",
    [
        "if e is None:\n    return 0\nif e is Small:\n    return e.n\nreturn 1",
        "if e is not Error:\n    return 0\nif e is Small:\n    return e.n\nreturn 1",
        "return e is not None and e is Small ? e.n : 0",
        "if e is None:\n    return 0\nreturn match e:\n    s: Small => s.n\n    _ => 1",
        # A test that somebody wrote before the one for None was there.
        "if e is None:\n    return 0\nif e is Error:\n    return 1\nreturn 2",
    ],
)
def test_the_value_of_a_protocol_can_be_tested_for_a_record(body: str) -> None:
    record = "record Small:\n    message: string\n    n: int32\n\n"
    source = f"{record}fn f(e: Option[Error]) -> int32:\n{indent(body, '    ')}\n"
    SemanticAnalyzer(Parser(Lexer("narrow.sl", source.splitlines()).tokenize()).parse()).analyze()
