from collections.abc import Callable
from typing import Any
from pathlib import Path

import pytest

from conftest import find_all, find_first
from src.parser import ASTType


def test_generic_function_declaration_preserves_type_parameters(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn identity[T](value: T) -> T:\n    return value\n")

    function = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert function is not None
    assert function.value.type_parameters == ("T",)
    assert function.value.params[0].type_name == "T"
    assert function.value.return_type_name == "T"


def test_generic_bounds_preserve_bounded_and_unbounded_parameters(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn use[T, U: Sized](value: T, other: U) -> T:\n    return value\n")

    function = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert function is not None
    assert function.value.type_parameters == ("T", "U")
    assert function.value.type_parameter_bounds == (None, "Sized")


def test_generic_class_declaration_preserves_type_parameters(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("class Box[T]:\n    value: T\n")

    declaration = ast["body"][0]
    assert declaration.metadata["type_parameters"] == ("T",)


def test_generic_class_bounds_preserve_bounded_and_unbounded_parameters(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("class Pair[T, U: Sized]:\n    first: T\n    second: U\n")

    declaration = ast["body"][0]
    assert declaration.metadata["type_parameters"] == ("T", "U")
    assert declaration.metadata["type_parameter_bounds"] == (None, "Sized")


def test_parameterized_generic_bound_preserves_type_node(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("protocol Container[T]:\n    value: T\nfn use[U: Container[int32]](value: U) -> None:\n    return\n")

    bound = ast["body"][1].value.type_parameter_bounds[0]
    assert bound.type == ASTType.GENERIC_TYPE
    assert bound.value == "Container"


def test_generic_class_inheritance_preserves_base_type_arguments(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("class Child[T](Base[T]):\n    value: T\n")

    declaration = ast["body"][0]
    assert declaration.metadata["type_parameters"] == ("T",)
    assert declaration.metadata["bases"] == ("Base",)
    base_type_arguments = declaration.metadata["base_type_arguments"]
    assert base_type_arguments[0].value == "Base"
    assert base_type_arguments[0].children[0].value == "T"


def test_explicit_generic_applications_are_call_metadata(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    identity[int32](42)\n    Box[int32](42)\n")

    calls = find_all(ast, ASTType.CALL_EXPRESSION)
    assert [call.value for call in calls] == ["identity", "Box"]
    assert all(call.metadata["type_arguments"][0].value == "INT32" for call in calls)


def test_explicit_generic_function_value_preserves_specialization_metadata(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn identity[T](value: T) -> T:\n    return value\n\nfn main() -> None:\n    let f = identity[int32]\n")

    declaration = find_all(ast, ASTType.VARIABLE_DECLARATION)[0]
    value = declaration.children[0]
    assert value.type == ASTType.IDENTIFIER
    assert [argument.value for argument in value.metadata["type_arguments"]] == ["INT32"]


def test_parser_defers_ambiguous_lowercase_generic_reference_to_analysis(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse(
        "class widget:\n    value: int32 = 1\n"
        "fn identity[T](value: T) -> T:\n    return value\n"
        "fn main() -> None:\n    let f = identity[widget]\n"
    )

    declaration = find_all(ast, ASTType.VARIABLE_DECLARATION)[0]
    value = declaration.children[0]
    assert value.type == ASTType.INDEX_EXPRESSION
    assert value.children[0].value == "identity"
    assert value.children[1].value == "widget"


def test_explicit_generic_function_value_accepts_multiple_lowercase_types(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let f = choose[widget, gadget]\n")

    declaration = find_all(ast, ASTType.VARIABLE_DECLARATION)[0]
    value = declaration.children[0]
    assert value.type == ASTType.IDENTIFIER
    assert [argument.value for argument in value.metadata["type_arguments"]] == ["widget", "gadget"]


def test_normative_grammar_allows_standalone_explicit_generic_values() -> None:
    grammar = Path("src/parser/sigil.ebnf").read_text()
    factor = grammar.split("factor = ", 1)[1].split("call_expression = ", 1)[0]

    assert "| explicit_generic_function_value" in factor


def test_generic_application_does_not_change_lists_or_indexing(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let values = [1, 2]\n    values[0]\n    plain(1)\n")

    assert find_first(ast, ASTType.LIST_LITERAL) is not None
    calls = find_all(ast, ASTType.CALL_EXPRESSION)
    assert len(calls) == 1
    assert calls[0].value == "plain"


def test_explicit_generic_application_supports_member_calls(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    box.convert[string]('x')\n")

    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert call.value == "convert"
    assert call.metadata["type_arguments"][0].value == "STRING"


@pytest.mark.parametrize(
    ("annotation", "name"),
    [
        ("fs.File", "fs.File"),
        ("app.nums.Item", "app.nums.Item"),
        ("boxes.Box[int32]", "boxes.Box"),
        ("boxes.Box[boxes.Item]", "boxes.Box"),
    ],
)
def test_annotation_accepts_a_type_of_an_imported_module(
    parse: Callable[[str], dict[str, Any]], annotation: str, name: str
) -> None:
    source = f"fn use(value: {annotation}) -> {annotation}:\n    let copy: {annotation} = value\n    return copy\n"

    [function] = parse(source)["body"]

    assert function.value.params[0].type_name == name
    assert function.value.return_type_name == name
    assert function.children[0].value.type_name == name
