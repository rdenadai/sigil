"""A lambda of a method can capture a value taken from `self`, unless that value can hold `self`."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

TYPES = """record Point:
    x: int32

protocol Named:
    fn name(self) -> string:
        ...

class Plain:
    pub n: int32 = 1

class Cell[T]:
    pub item: T

    fn new(item: T):
        self.item = item

class Node:
    pub n: int32 = 1

class Holder(Node):
    pub owner: Owner

    fn new(owner: Owner):
        self.owner = owner

"""


def errors(kind: str, taken: str = "self.value", use: str = "taken") -> list[tuple[str | None, str]]:
    source = f"""{TYPES}class Owner:
    value: {kind}

    fn new(value: {kind}):
        self.value = value

    fn make(self) -> {kind}:
        return self.value

    fn run(self) -> None:
        let taken = {taken}
        let again = taken
        let act = lambda n: int32 -> None => print({use} == {use})
        act(1)

fn main() -> None:
    print('ok')
"""
    ast = Parser(Lexer("capture.sl", source.splitlines()).tokenize()).parse()
    try:
        SemanticAnalyzer(ast).analyze()
    except SemanticExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]
    return []


@pytest.mark.parametrize(
    "kind",
    [
        "int32",
        "string",
        "list[int32]",
        "map[string, int32]",
        "Option[int32]",
        "tuple[int32, string]",
        "Point",
        "Plain",
        "Cell[int32]",
        "Cell[Plain]",
    ],
)
@pytest.mark.parametrize("taken", ["self.value", "self.make()"])
@pytest.mark.parametrize("use", ["taken", "again"])
def test_a_value_that_cannot_hold_the_receiver_is_captured(kind: str, taken: str, use: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    assert errors(kind, taken, use) == []


@pytest.mark.parametrize(
    "kind", ["Holder", "Node", "Named", "Callable[int32]", "Cell[Named]", "Option[Node]", "list[Holder]"]
)
def test_a_value_that_can_hold_the_receiver_is_not_captured(kind: str) -> None:
    [(code, message)] = [error for error in errors(kind, "self.make()") if error[0] == "E0381"]
    assert "Lambdas cannot capture 'taken'" in message
    assert "uncollectable cycle" in message


@pytest.mark.parametrize("use", ["taken.value", "again.value", "self.value"])
def test_the_receiver_is_not_captured(use: str) -> None:
    assert errors("int32", "self", use) == [
        ("E0381", "Lambdas cannot capture self because this creates an uncollectable cycle")
    ]


def test_a_lambda_parameter_hides_an_alias_of_the_receiver() -> None:
    source = "class User:\n    fn run(self) -> int32:\n        let me = self\n"
    source += "        let twice = lambda me: int32 -> int32 => me * 2\n        return twice(2)\n"
    SemanticAnalyzer(Parser(Lexer("hidden.sl", source.splitlines()).tokenize()).parse()).analyze()
