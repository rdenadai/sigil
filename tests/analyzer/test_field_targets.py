"""An assignment to a field of a field is checked against the field that it names."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

CLASSES = """record Point:
    x: int32

protocol Counted:
    n: int32

class Leaf:
    pub name: string = 'leaf'
    pub n: int32 = 1
    pub const fixed: int32 = 1
    pub point: Point = Point { x: 1 }
    pub maybe: Option[int64]

class Inner:
    pub leaf: Leaf = Leaf()
    pub const counted: Counted = Leaf()
    pub open: Counted = Leaf()

class Outer:
    pub inner: Inner = Inner()

    fn get(self) -> Inner:
        return self.inner

"""


def errors(statement: str) -> list[tuple[str | None, str]]:
    source = f"{CLASSES}fn main() -> None:\n    let outer = Outer()\n    {statement}\n"
    ast = Parser(Lexer("target.sl", source.splitlines()).tokenize()).parse()
    try:
        SemanticAnalyzer(ast).analyze()
    except SemanticExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]
    return []


@pytest.mark.parametrize("holder", ["outer.inner.leaf", "outer.get().leaf", "outer.inner.open"])
@pytest.mark.parametrize("change", ["n := 2", "n += 2", "n++", "n--"])
def test_a_field_of_any_depth_is_assigned(holder: str, change: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    assert errors(f"{holder}.{change}") == []


@pytest.mark.parametrize("statement", ["name := 'x'", "maybe := 3", "maybe := None", "point := Point { x: 2 }"])
def test_the_value_takes_the_type_of_the_named_field(statement: str) -> None:
    assert errors(f"outer.inner.leaf.{statement}") == []


@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("outer.inner.leaf.name := 1", "E0300", "Cannot assign int32 to string"),
        ("outer.get().leaf.n := 'x'", "E0300", "Cannot assign string to int32"),
        ("outer.inner.leaf := Inner()", "E0300", "Cannot assign Inner to Leaf"),
        ("outer.inner.leaf.fixed := 2", "E0366", "Cannot assign to constant member 'fixed'"),
        ("outer.inner.leaf.fixed += 2", "E0366", "Cannot assign to constant member 'fixed'"),
        ("outer.inner.leaf.fixed++", "E0366", "Postfix increment requires mutable target"),
        ("outer.inner.leaf.name++", "E0300", "Postfix increment requires numeric target"),
        ("outer.inner.leaf.point.x := 2", "E0366", "Cannot assign to immutable record field 'x'"),
        ("outer.inner.leaf.point.x++", "E0366", "Postfix increment requires mutable target"),
        ("outer.inner.leaf.n = 2", "E0367", "Cannot initialize an initialized member with '='"),
        ("outer.inner.leaf.other := 2", "E0362", "Unknown member 'other' on 'Leaf'"),
    ],
)
def test_an_invalid_assignment_names_the_last_field(statement: str, code: str, message: str) -> None:
    assert errors(statement) == [(code, message)]


def test_a_constant_protocol_field_is_not_assigned_through() -> None:
    assert [code for code, _ in errors("outer.inner.counted.n := 2")] == ["E0366"]
