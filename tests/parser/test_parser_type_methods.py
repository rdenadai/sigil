"""A type of the language before a method, as in docs/examples/03-advanced/16k-default-parse-bounds.sl."""

import pytest

from conftest import find_first
from src.parser import ASTType, ParserError


@pytest.mark.parametrize(
    ("source", "name", "arguments"),
    [
        ("int32.default()", "int32", 0),
        ("string.parse('a')", "string", 0),
        ("list[int32].default()", "list", 1),
        ("list[Item].default()", "list", 1),
        ("map[string, list[Item]].default()", "map", 2),
        ("array[int32, 3].default()", "array", 2),
        ("tuple[int32, string].default()", "tuple", 2),
        ("Option[int32].default()", "Option", 1),
    ],
)
def test_a_type_can_stand_before_a_method(parse, source: str, name: str, arguments: int) -> None:
    node = find_first(parse(f"fn main() -> None:\n    let x = {source}\n"), ASTType.CLASS_MEMBER_ACCESS)
    assert (node.value, len(node.metadata.get("type_arguments", ()))) == (name, arguments)
    assert node.children[0].type == ASTType.CALL_EXPRESSION


@pytest.mark.parametrize("source", ["int32", "list[int32]", "list[int32](3)", "list[0]"])
def test_a_type_alone_is_no_value(parse, source: str) -> None:
    with pytest.raises((ParserError, ExceptionGroup)):
        parse(f"fn main() -> None:\n    let x = {source}\n")


def test_a_cast_stays_a_cast(parse) -> None:
    assert find_first(parse("fn main() -> None:\n    let x = int32('3')\n"), ASTType.CAST_EXPRESSION) is not None


def test_self_is_the_class_with_its_type_parameters(parse) -> None:
    source = "class Box[T]:\n    pub static fn make() -> Self:\n        return Self.empty()\n"
    node = find_first(parse(source), ASTType.CLASS_MEMBER_ACCESS)
    assert (node.value, [name.value for name in node.metadata["type_arguments"]]) == ("Box", ["T"])


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("fn main() -> None:\n    let x = Self.default()\n", "there is none here"),
        ("class A:\n    fn f() -> None:\n        let x = Self\n", "'Self' is no value"),
        ("class A:\n    x: int32\nfn f() -> None:\n    let x = Self.y\n", "there is none here"),
    ],
)
def test_self_without_a_class_or_a_member(parse, source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        parse(source)
    assert message in str(caught.value.exceptions[0])
