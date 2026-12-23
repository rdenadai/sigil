"""A protocol can be used above its declaration, and every check made there is the one made below it."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

NAMED = """protocol Named:
    fn name(self) -> string:
        ...

"""
BLOCKING_CLASS = """class Late:
    pub fn name(self) -> string:
        return input()

"""
BOX = """class Box[T: Named]:
    pub item: T

    fn new(item: T):
        self.item = item

"""
MAIN = "fn main() -> None:\n    print('ok')\n"


def codes(*declarations: str) -> list[str | None]:
    source = "".join(declarations) + MAIN
    ast = Parser(Lexer("order.sl", source.splitlines()).tokenize()).parse()
    try:
        SemanticAnalyzer(ast).analyze()
    except SemanticExceptionGroup as group:
        return [error.code for error in group.exceptions]
    except SemanticError as error:
        return [error.code]
    return []


@pytest.mark.parametrize(
    ("use", "protocol"),
    [
        pytest.param("fn show(value: Named) -> string:\n    return value.name()\n\n", NAMED, id="function"),
        pytest.param("fn show[T: Named](value: T) -> string:\n    return value.name()\n\n", NAMED, id="bound"),
        pytest.param(
            f"{BOX}fn show(box: Box[A]) -> string:\n    return box.item.name()\n\n"
            "class A:\n    fn name(self) -> string:\n        return 'a'\n\n",
            NAMED,
            id="class_bound",
        ),
        pytest.param(
            "class Holder:\n    inner: Named\n\n    fn new(inner: Named):\n        self.inner = inner\n\n"
            "    fn show(self) -> string:\n        return self.inner.name()\n\n",
            NAMED,
            id="field",
        ),
        pytest.param(
            "fn show(value: Tagged) -> string:\n    return value.tag\n\n",
            "protocol Tagged:\n    tag: string\n\n",
            id="protocol_field",
        ),
        pytest.param(
            "fn show(value: Linked) -> string:\n    return value.link().name()\n\n",
            f"protocol Linked:\n    fn link(self) -> Named:\n        ...\n\n{NAMED}",
            id="protocol_naming_a_later_protocol",
        ),
        pytest.param(
            "fn first[S: Source[Item = int32]](source: S) -> int32:\n    return source.get() + 1\n\n",
            "protocol Source:\n    type Item\n    fn get(self) -> Item:\n        ...\n\n",
            id="associated_type",
        ),
        pytest.param(
            "record Point:\n    x: int32\n\nclass Cell[T: HasX]:\n    pub item: T\n\n"
            "    fn new(item: T):\n        self.item = item\n\n"
            "fn show(cell: Cell[Point]) -> int32:\n    return cell.item.x\n\n",
            "protocol HasX:\n    x: int32\n\n",
            id="record_bound",
        ),
    ],
)
def test_a_protocol_can_follow_its_use(use: str, protocol: str) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    assert codes(use, protocol) == []
    assert codes(protocol, use) == []


@pytest.mark.parametrize(
    ("use", "code"),
    [
        pytest.param("fn make() -> Named:\n    return Late()\n\n", "E0305", id="conversion"),
        pytest.param(f"{BOX}fn take(box: Box[Late]) -> None:\n    print('box')\n\n", "E0304", id="class_bound"),
        pytest.param(f"{BOX}class Child(Box[Late]):\n    pub n: int32 = 0\n\n", "E0304", id="base_bound"),
        pytest.param(
            "fn name_of[T: Named](value: T) -> string:\n    return value.name()\n\n"
            "fn go() -> string:\n    return name_of(Late())\n\n",
            "E0304",
            id="call_bound",
        ),
    ],
)
def test_conformance_is_checked_against_a_later_protocol(use: str, code: str) -> None:
    assert codes(BLOCKING_CLASS, use, NAMED) == [code]
    assert codes(NAMED, BLOCKING_CLASS, use) == [code]


def test_a_bound_names_the_member_that_a_later_protocol_requires() -> None:
    empty = "class Late:\n    pub n: int32 = 0\n\n"
    assert codes(empty, BOX, "fn take(box: Box[Late]) -> None:\n    print('box')\n\n", NAMED) == ["E0304"]


def test_a_later_protocol_keeps_the_effects_of_its_defaults() -> None:
    use = "async fn show(value: Asking) -> string:\n    return value.name()\n\n"
    protocol = "protocol Asking:\n    fn name(self, prompt: string = input()) -> string:\n        ...\n\n"
    assert codes(use, protocol) == ["E0374"]
