# Coverage: docs/examples/03-advanced/16c-row-types.sl
from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.parser import ASTType


def _rows(ast: dict[str, Any]) -> list[Any]:
    function = ast["body"][0]
    types = [param.declared_type for param in function.value.params] + [function.value.return_type_node]
    rows = [row for type_node in types for row in find_all(type_node, ASTType.ROW_TYPE)]
    for declaration in find_all(ast, ASTType.VARIABLE_DECLARATION):
        rows.extend(find_all(declaration.value.declared_type, ASTType.ROW_TYPE))
    return rows


def test_open_closed_and_tail_rows_parse_in_type_positions(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn f[R: row](a: { name: string, ... }, b: { name: string }, c: { name: string, ...R }) -> "
        "{ name: string, ...R }:\n"
        "    let d: list[{ age: int32, }] = []\n"
        "    return c\n"
    )

    rows = _rows(ast)
    shapes = [(row.metadata["open"], row.metadata["tail"], [field.value for field in row.children]) for row in rows]
    assert (True, None, ["name"]) in shapes
    assert (False, None, ["name"]) in shapes
    assert shapes.count((True, "R", ["name"])) == 2
    assert (False, None, ["age"]) in shapes
    function = ast["body"][0].value
    assert function.type_parameter_bounds[0] == "row"
    assert function.return_type_node.type == ASTType.ROW_TYPE


def test_row_return_type_keeps_its_effect_clause(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn f() -> { a: int32, ..., } & {IO}:\n    pass\n")

    function = ast["body"][0].value
    assert function.return_type_node.metadata == {"open": True, "tail": None}
    assert function.effects == ("IO",)


@pytest.mark.parametrize(
    ("annotation", "message"),
    [
        ("{}", "at least one field"),
        ("{ ... }", "at least one field"),
        ("{ ..., a: int32 }", "must be the last item"),
        ("{ ...R, a: int32 }", "must be the last item"),
    ],
)
def test_invalid_rows_are_parse_errors(parse: Callable[[str], dict[str, Any]], annotation: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse(f"fn f(x: {annotation}) -> None:\n    pass\n")

    assert message in str(error.value.exceptions[0])


@pytest.mark.parametrize("target", ["id[{ name: string, ... }](user)", "pick[int32, { name: string }](1, user)"])
def test_row_is_an_explicit_type_argument(parse: Callable[[str], dict[str, Any]], target: str) -> None:
    call = find_first(parse(f"let found = {target}\n"), ASTType.CALL_EXPRESSION)

    assert call is not None
    assert call.metadata["type_arguments"][-1].type == ASTType.ROW_TYPE
