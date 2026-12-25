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


KNOWN = "let y = x\nif y is None:\n    return 0\n"


@pytest.mark.parametrize(
    "body",
    [
        "if n > 1:\n    y := None\nelse:\n    return y.size\nreturn 0",
        "if n > 1:\n    y := None\nelse if y.size > 2:\n    print(1)\nreturn 0",
        "if n > 1:\n    y := None\n    return 1\nreturn y.size",
        "if n > 1:\n    if n > 2:\n        y := None\n        return 1\n    print(y.size)\nreturn y.size",
        "match n:\n    1 => y := None\n    _ => print(y.size)\nreturn 0",
        "match n:\n    1 => match n:\n        1 => y := None\n        _ => print(y.size)\n    _ => print(y.size)\nreturn 0",
        "let z = match n:\n    1 => y := Folder()\n    _ => y.next\nreturn 0",
        "let z = n == 1 ? (y := None) : y\nreturn 0",
        "for i in 0..n:\n    if i == 2:\n        y := None\n        return 1\n    print(y.size)\nreturn y.size",
        "for i in 0..n:\n    if i == 2:\n        y := None\n        break\n    print(y.size)\nreturn 0",
        "loop y.size > n:\n    if n == 2:\n        y := None\n        break\nreturn 0",
        "for i in 0..n:\n    for j in 0..n:\n        if j == i:\n            y := None\n            return 1\n"
        "    print(y.size)\nreturn y.size",
        "for c in y.name:\n    y := None\nreturn 0",
        "for i in 0..n:\n    loop:\n        y := None\n        return 1\nreturn y.size",
        "try:\n    if n == 1:\n        y := None\n        return 1\n    print(y.size)\nfinally:\n    print(1)\nreturn y.size",
        "if n > 1:\n    y := None\n    return 1\nlet later = lambda => y.size\nreturn later()",
    ],
)
def test_an_assignment_ends_it_only_for_the_code_after_it(body: str) -> None:
    analyze(KNOWN + body, "x: Option[Folder], n: int32", "int32")


@pytest.mark.parametrize(
    "body",
    [
        "if n > 1:\n    y := None\nreturn y.size",
        "if n > 1:\n    print(1)\nelse:\n    y := None\nreturn y.size",
        "if n > 1:\n    y := None\n    print(y.size)\nreturn 0",
        "if n > 1:\n    if n > 2:\n        y := None\n    else:\n        return 1\nreturn y.size",
        "if n > 1 and (y := None) is None and n > 2:\n    print(1)\nelse:\n    return y.size\nreturn 0",
        "match n:\n    1 => y := None\n    _ => print(1)\nreturn y.size",
        "match n:\n    1 if (y := None) is None and n > 2 => print(1)\n    _ => print(y.size)\nreturn 0",
        "match n:\n    1 => match n:\n        1 => y := None\n        _ => print(1)\n    _ => print(2)\nreturn y.size",
        "let z = n == 1 ? (y := None) : y\nreturn y.size",
        "for i in 0..n:\n    print(y.size)\n    y := None\nreturn 0",
        "for i in 0..n:\n    print(y.size)\n    if i == 2:\n        y := None\n        continue\nreturn 0",
        "for i in 0..n:\n    if i == 2:\n        y := None\n        break\nreturn y.size",
        "loop y.size > n:\n    y := y.next\nreturn 0",
        "loop n > 2:\n    if n == 4:\n        y := None\n        break\nreturn y.size",
        "for i in 0..n:\n    print(y.size)\n    for j in 0..n:\n        if j == i:\n            y := None\n            break\n"
        "return 0",
        "try:\n    y := None\nfinally:\n    print(y.size)\nreturn 0",
        "try:\n    print(1)\nfinally:\n    y := None\nreturn y.size",
        "try:\n    y := None\nfinally:\n    y := None\nreturn y.size",
        "for i in 0..n:\n    try:\n        if i == 2:\n            break\n        return 1\n    finally:\n        y := None\n"
        "return y.size",
        "for i in 0..n:\n    print(y.size)\n    try:\n        if i == 2:\n            continue\n        return 1\n"
        "    finally:\n        y := None\nreturn 0",
    ],
)
def test_an_assignment_ends_it_on_each_path_that_goes_through_it(body: str) -> None:
    assert "Type 'Option[Folder]' has no members" in errors(KNOWN + body, "x: Option[Folder], n: int32", "int32")


@pytest.mark.parametrize(
    ("body", "narrowed"),
    [
        ("try:\n    let a = try g(n)\n    y := None\n    return Ok(1)\ncatch e:\n    return Ok(y.size)", False),
        (
            "try:\n    let a = try g(n)\n    y := None\n    return Ok(1)\ncatch e:\n    print(e)\nreturn Ok(y.size)",
            False,
        ),
        ("try:\n    let a = try g(n)\ncatch e:\n    y := None\nreturn Ok(y.size)", False),
        ("try:\n    let a = try g(n)\ncatch e:\n    y := None\n    return Ok(2)\nreturn Ok(y.size)", True),
        (
            "try:\n    let a = try g(n)\ncatch e:\n    y := None\n    return Ok(2)\nfinally:\n    print(y.size)\nreturn Ok(1)",
            False,
        ),
    ],
)
def test_an_error_can_leave_a_try_before_or_after_an_assignment(body: str, narrowed: bool) -> None:
    source = f"{CLASS}fn g(n: int32) -> Result[int32, string]:\n    return n > 1 ? Err('bad') : Ok(n)\n\n"
    source += "fn f(x: Option[Folder], n: int32) -> Result[int32, string]:\n"
    source += indent(KNOWN.replace("return 0", "return Ok(0)") + body, "    ")
    tree = Parser(Lexer("narrow.sl", source.splitlines()).tokenize()).parse()
    if narrowed:
        SemanticAnalyzer(tree).analyze()
        return
    with pytest.raises(ExceptionGroup, match="Semantic") as found:
        SemanticAnalyzer(tree).analyze()
    assert ["Type 'Option[Folder]' has no members"] == [item.message for item in found.value.exceptions]


def test_what_a_block_finds_out_stays_in_the_block() -> None:
    found = "if n > 1:\n    assert y is not None\nelse:\n    assert y is not None\n"
    body = f"let y = x\n{found}return y.size"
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
