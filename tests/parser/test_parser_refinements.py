"""Refinement types, as in docs/examples/04-expert/31-refinement-types.sl."""

from __future__ import annotations

import pytest

from src.lexer import TokenAnnotationTypes
from src.parser import ASTType, Parser


def test_a_refinement_type_keeps_its_base_and_its_condition(lex) -> None:
    line = "type Port = int32 where 1 <= value <= 65535  # a TCP port"
    (node,) = Parser(lex(line), [line]).parse()["body"]
    assert (node.type, node.value) == (ASTType.REFINEMENT_DECLARATION, "Port")
    assert node.metadata["base"].value == TokenAnnotationTypes.INT32
    clause = node.metadata["where"]
    assert (clause.type, clause.value) == (ASTType.CONTRACT_CLAUSE, "where")
    assert clause.metadata["source_text"] == "1 <= value <= 65535"
    assert clause.children[0].type == ASTType.CHAINED_COMPARISON_EXPRESSION


def test_a_refinement_type_can_be_exported(parse) -> None:
    (node,) = parse("export type Pair = tuple[int32, int32] where ordered(value)\n")["body"]
    assert node.type == ASTType.EXPORT_DECLARATION
    assert node.children[0].metadata["base"].type == ASTType.GENERIC_TYPE


def test_a_type_without_a_condition_is_an_alias(parse) -> None:
    """See docs/examples/03-advanced/15i-type-aliases.sl."""
    (names, exported) = parse("type Names = list[string]\nexport type Size = int64\n")["body"]
    assert (names.type, names.value) == (ASTType.TYPE_ALIAS_DECLARATION, "Names")
    assert names.metadata["base"].type == ASTType.GENERIC_TYPE
    assert exported.children[0].type == ASTType.TYPE_ALIAS_DECLARATION


def test_the_words_of_a_refinement_type_stay_names(parse) -> None:
    source = "fn f(value: int32, where: int32) -> int32:\n    let port = Port.from(value)\n    return where\n"
    (node,) = parse(source)["body"]
    assert [parameter.name for parameter in node.value.params] == ["value", "where"]
    assert node.children[0].children[0].children[0].value == "from"


@pytest.mark.parametrize(
    ("source", "message", "code"),
    [
        ("type Port = int32 where\n", "Unexpected token in expression", None),
        ("type Port = int32 where value > 0, 'low'\n", "Expected a new line after the statement", "E0388"),
        ("type Some[T] = list[T] where len(value) > 0\n", "The type 'Some' cannot have parameters", "E0400"),
        ("type Some[T] = list[T]\n", "The type 'Some' cannot have parameters", "E0400"),
        ("type Port = int32 were value > 0\n", "Expected a new line after the statement", "E0388"),
        ("type = int32 where value > 0\n", "Expected a name", None),
    ],
)
def test_what_a_refinement_type_cannot_be(parse, source: str, message: str, code: str | None) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        parse(source)
    error = raised.value.exceptions[0]
    assert message in str(error)
    assert code is None or error.code == code  # type: ignore[attr-defined]
