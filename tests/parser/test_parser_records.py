from collections.abc import Callable
from typing import Any

from conftest import find_first
from src.parser import ASTType


def test_generic_record_declaration_preserves_fields_and_type_parameters(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("record Pair[T]:\n    first: T\n    second: T = 0\n")

    declaration = ast["body"][0]
    assert declaration.type == ASTType.RECORD_DECLARATION
    assert declaration.value == "Pair"
    assert declaration.metadata["type_parameters"] == ("T",)
    assert [field.value.name for field in declaration.children] == ["first", "second"]
    assert declaration.children[0].value.type_name == "T"
    assert declaration.children[1].children[0].value == "0"


def test_named_generic_record_literal_preserves_type_arguments_and_fields(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("let pair = Pair[int32] { first: 1, second: 2 }")

    literal = find_first(ast, ASTType.RECORD_LITERAL)
    assert literal is not None
    assert literal.value == "Pair"
    assert literal.metadata["type_arguments"][0].value == "INT32"
    assert [field.value for field in literal.children] == ["first", "second"]
    assert [field.children[0].value for field in literal.children] == ["1", "2"]


def test_a_written_none_is_the_type_of_a_field(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "record Pair:\n    empty: None\n    given = None\n"
        "enum Event:\n    Sent { empty: None }\n"
        "class Keeper:\n    static empty: None = None\n    given = None\n"
    )

    def written(declaration: Any) -> list[bool]:
        return [field.value.declared_type is not None for field in declaration.children]

    record, event, keeper = ast["body"]
    assert written(record) == [True, False]
    assert written(event.children[0]) == [True]
    assert written(keeper) == [True, False]
