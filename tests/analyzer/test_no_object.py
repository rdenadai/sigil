"""`self` and `super` in code of a class that runs without an object."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser

STATIC = "A static method has no object: remove `static`, or take the object as a parameter"
BEFORE = "The object does not exist yet: use a static method or the other parameters, or `self` in the body of `new`"

CLASSES = """class Base:
    pub size: int32 = 5

    pub fn add(self, k: int32) -> int32:
        return k

class Child(Base):
    pub n: int32 = 0

"""


def errors(members: str) -> list[SemanticError]:
    source = CLASSES + "".join(f"    {line}\n" for line in members.splitlines())
    try:
        SemanticAnalyzer(Parser(Lexer("m.sl", source.splitlines()).tokenize()).parse()).analyze()
    except ExceptionGroup as group:
        return list(group.exceptions)
    except SemanticError as error:
        return [error]
    return []


@pytest.mark.parametrize("use", ["self.add(1)", "super.add(1)", "self.size"])
@pytest.mark.parametrize(
    ("members", "help"),
    [
        ("pub static fn go() -> int32:\n    return USE", STATIC),
        ("pub static fn go(k: int32 = USE) -> int32:\n    return k", STATIC),
        ("pub static fn go(k: int32) -> int32:\n    requires USE > 0\n    return k", STATIC),
        ("pub static fn go(k: int32) -> int32:\n    ensures USE > 0\n    return k", STATIC),
        ("pub static fn go() -> int32:\n    fn inner() -> int32:\n        return USE\n    return inner()", STATIC),
        ("pub static fn go() -> int32:\n    let act = lambda => USE\n    return act()", STATIC),
        ("fn new(k: int32 = USE):\n    print(k)", BEFORE),
        ("fn new(k: int32):\n    requires USE > 0\n    print(k)", BEFORE),
    ],
)
def test_code_without_an_object_cannot_name_it(members: str, help: str, use: str) -> None:
    found = errors(members.replace("USE", use))
    name = use.split(".")[0]
    assert found
    assert {(error.code, error.message, error.help) for error in found} == {
        ("E0361", f"Undefined variable '{name}'", help)
    }


def test_a_static_method_cannot_write_to_a_field() -> None:
    [error] = errors("pub static fn go() -> None:\n    self.size := 1")
    assert (error.code, error.help) == ("E0361", STATIC)


@pytest.mark.parametrize("use", ["self.add(1)", "super.add(1)", "self.size"])
@pytest.mark.parametrize(
    "members",
    [
        "pub static fn before() -> int32:\n    return 1\n\npub fn go(self, k: int32 = USE) -> int32:\n    return k",
        "pub fn go(self) -> int32:\n    requires USE > 0\n    return USE",
        "pub other: int32 = USE",
        "fn new(k: int32 = 1):\n    print(USE + k)",
    ],
)
def test_code_with_an_object_can_name_it(members: str, use: str) -> None:
    assert errors(members.replace("USE", use)) == []
