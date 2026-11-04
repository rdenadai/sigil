from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all
from src.lexer import TokenKeyword
from src.parser import ASTType


def test_parser_accepts_nested_junction_values_and_type_alternatives(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse(
        "fn main() -> None:\n"
        "    let mixed: any[int32, string] = any(1, 'x')\n"
        "    let nested: any[all[int32], int32] = any(all(1, 2), 3)\n"
    )

    values = find_all(ast, ASTType.JUNCTION_LITERAL)
    declarations = find_all(ast, ASTType.VARIABLE_DECLARATION)
    types = [declaration.value.declared_type for declaration in declarations]

    assert [node.value for node in values] == [TokenKeyword.ANY, TokenKeyword.ANY, TokenKeyword.ALL]
    assert [node.value for node in types] == [TokenKeyword.ANY, TokenKeyword.ANY]
    assert len(types[0].children) == 2
    assert types[1].children[0].type == ASTType.JUNCTION_TYPE
    assert len(values[0].children) == 2


def test_parser_accepts_indexing_junction_expressions(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let value = any(1, 2)[0]\n")

    indices = find_all(ast, ASTType.INDEX_EXPRESSION)
    assert len(indices) == 1
    assert indices[0].children[0].type == ASTType.JUNCTION_LITERAL


def test_parser_indexes_junction_with_identifier(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let values = any(1, 2)\n    let i = 1\n    let view = values[i]\n")

    indices = find_all(ast, ASTType.INDEX_EXPRESSION)
    assert len(indices) == 1
    assert indices[0].children[0].value == "values"
    assert indices[0].children[1].value == "i"


def test_parser_indexes_junction_with_uppercase_identifier(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let values = any(1, 2)\n    let Count = 0\n    let view = values[Count]\n")

    indices = find_all(ast, ASTType.INDEX_EXPRESSION)
    assert len(indices) == 1
    assert indices[0].children[1].value == "Count"


def test_parser_indexes_projected_junction_field(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let result = items.value[Count]\n")
    indices = find_all(ast, ASTType.INDEX_EXPRESSION)

    assert len(indices) == 1
    assert indices[0].children[0].type == ASTType.CLASS_MEMBER_ACCESS
    assert indices[0].children[1].value == "Count"


def test_parser_indexes_junction_with_call_containing_comma(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let values = any(1, 2)\n    let view = values[choose(0, 1)]\n")
    indices = find_all(ast, ASTType.INDEX_EXPRESSION)

    assert len(indices) == 1
    assert indices[0].children[1].type == ASTType.CALL_EXPRESSION


def test_parser_indexes_junction_with_integer_cast(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let view = values[int32(0)]\n")
    indices = find_all(ast, ASTType.INDEX_EXPRESSION)

    assert len(indices) == 1
    assert indices[0].children[1].type == ASTType.CAST_EXPRESSION


def test_parser_calls_indexed_junction_view(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let view = actions[0](5)\n")
    call = next(node for node in find_all(ast, ASTType.CALL_EXPRESSION) if node.value == "__junction_index_call")

    assert call.metadata["junction_callable_receiver_expression"].type == ASTType.INDEX_EXPRESSION


@pytest.mark.parametrize("index", ["i", "choose(0, 1)"])
def test_parser_calls_indexed_junction_view_with_expression(
    parse: Callable[[str], dict[str, Any]], index: str
) -> None:
    ast = parse(f"fn main() -> None:\n    let view = actions[{index}](5)\n")
    call = next(node for node in find_all(ast, ASTType.CALL_EXPRESSION) if node.value == "__junction_index_call")

    assert call.metadata["junction_callable_receiver_expression"].type == ASTType.INDEX_EXPRESSION


@pytest.mark.parametrize("index", ["int32(0)", "indices[0]"])
def test_parser_calls_indexed_junction_view_with_compound_index(
    parse: Callable[[str], dict[str, Any]], index: str
) -> None:
    ast = parse(f"fn main() -> None:\n    let view = actions[{index}](5)\n")
    call = next(node for node in find_all(ast, ASTType.CALL_EXPRESSION) if node.value == "__junction_index_call")

    assert call.metadata["junction_callable_receiver_expression"].type == ASTType.INDEX_EXPRESSION


@pytest.mark.parametrize("receiver", ["box", "Box()"])
def test_parser_calls_indexed_junction_field_with_cast_index(
    parse: Callable[[str], dict[str, Any]], receiver: str
) -> None:
    ast = parse(f"fn main() -> None:\n    let view = {receiver}.actions[int32(0)](5)\n")
    call = next(node for node in find_all(ast, ASTType.CALL_EXPRESSION) if node.value == "__junction_index_call")

    assert call.metadata["junction_callable_receiver_expression"].type == ASTType.INDEX_EXPRESSION


def test_parser_accepts_member_access_on_temporary_junction(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let result = any(1, 2).values()\n")
    access = next(
        node for node in find_all(ast, ASTType.CLASS_MEMBER_ACCESS) if node.metadata.get("junction_receiver_expression")
    )

    assert access.children[0].type == ASTType.CALL_EXPRESSION
    assert access.metadata["junction_receiver_expression"].type == ASTType.JUNCTION_LITERAL


def test_parser_accepts_generic_method_on_temporary_junction(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let value = any(Box()).echo[int32](7)\n")
    access = next(
        node for node in find_all(ast, ASTType.CLASS_MEMBER_ACCESS) if node.metadata.get("junction_receiver_expression")
    )
    call = access.children[0]

    assert call.type == ASTType.CALL_EXPRESSION
    assert call.value == "echo"
    assert [argument.value for argument in call.metadata["type_arguments"]] == ["INT32"]


def test_parser_accepts_member_access_on_junction_returning_call(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn make() -> any[int32]:\n    return any(1, 2)\nfn main() -> None:\n    let result = make().values()\n"
    )
    access = next(
        node for node in find_all(ast, ASTType.CLASS_MEMBER_ACCESS) if node.metadata.get("junction_receiver_expression")
    )

    assert access.children[0].type == ASTType.CALL_EXPRESSION
    assert access.metadata["junction_receiver_expression"].type == ASTType.CALL_EXPRESSION


def test_parser_keeps_post_call_member_access_outside_call_arguments(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let result = factory.make(any(1, 2)).value\n")
    access = next(
        node for node in find_all(ast, ASTType.CLASS_MEMBER_ACCESS) if node.metadata.get("junction_receiver_expression")
    )

    receiver = access.metadata["junction_receiver_expression"]
    assert receiver.type == ASTType.CLASS_MEMBER_ACCESS
    assert receiver.children[0].type == ASTType.CALL_EXPRESSION
    assert receiver.children[0].children[0].type == ASTType.JUNCTION_LITERAL
    assert access.children[0].type == ASTType.CLASS_MEMBER_ACCESS
    assert access.children[0].value == "value"


def test_parser_accepts_junction_function_return_types(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn values() -> any[int32]:\n    return any(1, 2)\n")
    declaration = ast["body"][0]

    assert declaration.value.return_type_node.type == ASTType.JUNCTION_TYPE


def test_parser_accepts_mathematical_aliases_in_junction_types(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let possible: ∃[int32] = ∃(1)\n    let required: ∀[int32] = ∀(2)\n")
    declarations = find_all(ast, ASTType.VARIABLE_DECLARATION)

    assert [declaration.value.declared_type.value for declaration in declarations] == [
        TokenKeyword.ANY,
        TokenKeyword.ALL,
    ]
