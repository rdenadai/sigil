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
