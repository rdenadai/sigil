"""Enum declarations, variants with a dotted name, and variant patterns."""

from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.parser import ASTType, ParserError

Parse = Callable[[str], dict[str, Any]]

TREE = "enum Tree[T]:\n    Leaf\n    Node { left: Tree[T], value: T = 0, right: Tree[T], }\n"


def test_an_enum_holds_a_record_declaration_for_each_variant(parse: Parse) -> None:
    declaration = parse(TREE)["body"][0]

    assert declaration.type == ASTType.ENUM_DECLARATION
    assert declaration.value == "Tree"
    assert declaration.metadata["type_parameters"] == ("T",)
    assert [variant.value for variant in declaration.children] == ["Tree.Leaf", "Tree.Node"]
    assert [variant.metadata["enum"] for variant in declaration.children] == ["Tree", "Tree"]
    leaf, node = declaration.children
    assert leaf.children == []
    assert [field.value.name for field in node.children] == ["left", "value", "right"]
    assert node.children[1].children[0].value == "0"


def test_the_fields_of_a_variant_may_take_several_lines(parse: Parse) -> None:
    declaration = parse("enum Shape:\n    Rect {\n        width: int32,\n        height: int32,\n    }\n    Empty\n")[
        "body"
    ][0]

    assert [variant.value for variant in declaration.children] == ["Shape.Rect", "Shape.Empty"]


def test_an_enum_can_be_exported(parse: Parse) -> None:
    export = parse("export enum Color:\n    Red\n")["body"][0]

    assert export.value == "declaration"
    assert export.children[0].type == ASTType.ENUM_DECLARATION


@pytest.mark.parametrize(
    ("source", "name", "arguments"),
    [
        ("let a = Shape.Circle { radius: 1 }\n", "Shape.Circle", 0),
        ("let a = Tree[int32].Node { value: 1 }\n", "Tree.Node", 1),
        ("let a = shapes.Shape.Circle { radius: 1 }\n", "shapes.Shape.Circle", 0),
        ("let a = shapes.Tree[int32].Node { value: 1 }\n", "shapes.Tree.Node", 1),
    ],
)
def test_a_literal_names_its_variant(parse: Parse, source: str, name: str, arguments: int) -> None:
    literal = find_first(parse(source), ASTType.RECORD_LITERAL)

    assert literal is not None
    assert literal.value == name
    assert len(literal.metadata.get("type_arguments", ())) == arguments


def test_a_block_after_a_member_is_not_a_literal(parse: Parse) -> None:
    ast = parse("fn f(p: Point) -> int32:\n    if p.x:\n        return 1\n    return p.y\n")

    assert find_all(ast, ASTType.RECORD_LITERAL) == []


def test_variant_patterns(parse: Parse) -> None:
    ast = parse(
        "let r = match s:\n    Shape.Empty => 1\n    Shape.Circle { radius } => 2\n"
        "    shapes.Shape.Rect => 3\n    Named { name: 'x' } => 4\n    Other => 5\n"
    )

    patterns = find_all(ast, ASTType.STRUCT_PATTERN)
    assert [pattern.value for pattern in patterns] == ["Shape.Empty", "Shape.Circle", "shapes.Shape.Rect", "Named"]
    assert [bool(pattern.metadata.get("without_fields")) for pattern in patterns] == [True, False, True, False]
    other = find_first(ast, ASTType.IDENTIFIER_PATTERN)
    assert other is not None and other.value in {"radius", "Other"}


@pytest.mark.parametrize(
    ("source", "line", "text"),
    [
        ("enum A:\n    X {}\n", 2, "Variant 'X' has no fields"),
        ("enum A:\n    X(int32)\n", 2, "Expected a new line but got '('"),
        ("enum A:\n    X = 1\n", 2, "Expected a new line but got '='"),
        ("enum A:\n    ...\n", 2, "Expected a name but got '...'"),
        ("enum A:\n    pass\n", 2, "'pass' cannot name a variant: enum 'A' needs at least one"),
        ("enum A:\n    X\n    pass\n", 3, "'pass' cannot name a variant"),
        ("enum A:\nlet x = 1\n", 2, "Expected an indented block"),
        ("enum A:\n    X\n    fn f() -> int32:\n        return 1\n", 3, "Expected a name but got 'fn'"),
        ("let enum = 1\n", 1, "Expected a name but got 'enum'"),
    ],
)
def test_malformed_enums_are_rejected(parse: Parse, source: str, line: int, text: str) -> None:
    with pytest.raises(ExceptionGroup) as errors:
        parse(source)

    error = errors.value.exceptions[0]
    assert isinstance(error, ParserError)
    assert text in str(error)
    assert error.line == line


def test_a_variant_may_have_a_result_type(parse: Parse) -> None:
    # docs/examples/03-advanced/15h-gadts.sl
    source = "enum E[T]:\n    A { value: int64 } -> E[int64]\n    B -> E[list[T]]\n    C\n"
    results = [variant.metadata["result_type"] for variant in parse(source)["body"][0].children]

    assert results[0].type == ASTType.GENERIC_TYPE
    assert (results[0].value, len(results[0].children)) == ("E", 1)
    assert results[1].children[0].type == ASTType.GENERIC_TYPE
    assert results[2] is None


def test_an_arrow_needs_a_type(parse: Parse) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        parse("enum E[T]:\n    A ->\n")

    assert isinstance(raised.value.exceptions[0], ParserError)
