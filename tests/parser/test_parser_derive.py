"""`@derive` before a class, a record or an enum, as in docs/examples/03-advanced/16i-clone-and-derive.sl."""

import pytest

from conftest import find_first
from src.parser import ASTType, ParserError
from src.parser.decorators.statements import DERIVE

CLASS = "class A:\n    x: int32 = 1\n"


def names(node) -> list[str]:
    return [str(name.value) for name in node.metadata[DERIVE]]


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        (CLASS, ASTType.CLASS_DECLARATION),
        ("record A:\n    x: int32\n", ASTType.RECORD_DECLARATION),
        ("enum A:\n    B\n", ASTType.ENUM_DECLARATION),
        ("abstract " + CLASS, ASTType.CLASS_DECLARATION),
        ("export " + CLASS, ASTType.CLASS_DECLARATION),
    ],
)
def test_the_declaration_has_the_names(parse, source: str, kind: ASTType) -> None:
    node = find_first(parse(f"@derive(Equatable, Hashable)\n{source}"), kind)
    assert names(node) == ["Equatable", "Hashable"]


@pytest.mark.parametrize("source", ["@derive(Equatable)\n@trace\n", "@trace\n@derive(Equatable)\n"])
def test_a_class_can_have_decorators_too(parse, source: str) -> None:
    program = parse(source + CLASS)
    assert find_first(program, ASTType.DECORATOR) is not None
    assert names(find_first(program, ASTType.CLASS_DECLARATION)) == ["Equatable"]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@derive\n" + CLASS, "@derive takes the names of protocols"),
        ("@derive()\n" + CLASS, "@derive takes the names of protocols"),
        ("@derive(1)\n" + CLASS, "@derive takes the names of protocols"),
        ("@derive(Equatable)\n@derive(Hashable)\n" + CLASS, "Name every protocol in one @derive"),
        ("@derive(Equatable)\nfn f() -> None:\n    pass\n", "@derive goes only before a class, record or enum"),
        ("fn f() -> None:\n    @derive(Equatable)\n    class A:\n        x: int32 = 1\n", "@derive goes only before"),
    ],
)
def test_other_places_are_errors(parse, source: str, message: str) -> None:
    with pytest.raises((ParserError, ExceptionGroup)) as error:
        parse(source)
    group = error.value
    assert message in str(group.exceptions[0] if isinstance(group, ExceptionGroup) else group)
