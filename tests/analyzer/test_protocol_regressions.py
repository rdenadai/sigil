from textwrap import dedent

import pytest

from conftest import find_all
from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import ASTType, Parser


def parse_source(source: str):
    tokens = Lexer("protocol-regressions.sl", dedent(source).splitlines()).tokenize()
    return Parser(tokens).parse()


def test_rejects_unbound_nested_associated_type_on_protocol_member() -> None:
    ast = parse_source(
        """
        protocol Producer:
            type Item
            fn values(self) -> list[Item]:
                ...

        fn use(value: Producer) -> None:
            value.values()
        """
    )

    with pytest.RaisesGroup(
        pytest.RaisesExc(
            SemanticError,
            check=lambda error: error.message == "Protocol 'Producer' requires an associated type binding for 'Item'",
        )
    ):
        SemanticAnalyzer(ast).analyze()


def test_rejects_named_binding_on_generic_class() -> None:
    ast = parse_source(
        """
        class Box[T]:
            value: T

        fn use(value: Box[int32, Item=string]) -> None:
            return
        """
    )

    with pytest.raises(
        SemanticError,
        check=lambda error: error.message == "Generic class 'Box' does not accept associated type bindings",
    ):
        SemanticAnalyzer(ast).analyze()


def test_rejects_associated_type_shadowing_protocol_parameter() -> None:
    ast = parse_source(
        """
        protocol Invalid[T]:
            type T
            fn get(self) -> T:
                ...
        """
    )

    with pytest.RaisesGroup(
        pytest.RaisesExc(
            SemanticError,
            check=lambda error: error.message == "Protocol 'Invalid' associated type conflicts with type parameter 'T'",
        )
    ):
        SemanticAnalyzer(ast).analyze()


DISPLAY_CLASSES = """
protocol Display:
    fn display(self) -> string:
        ...

class Box:
    v: int32
    fn new(v: int32):
        self.v = v
    fn display(self) -> string:
        return `box {self.v}`

class Tag:
    name: string
    fn new(name: string):
        self.name = name
    fn display(self) -> string:
        return `#{self.name}`

class Plain:
    v: int32 = 0

fn show(items: list[Display]) -> None:
    return
"""


@pytest.mark.parametrize(
    ("statement", "literal_type"),
    [
        ("let items: list[Display] = [Box(1), Tag('z')]", "list[Display]"),
        ("let items: set[Display] = {Box(1), Tag('z')}", "set[Display]"),
        ("let items: map[string, Display] = {'b': Box(1), 't': Tag('z')}", "map[string, Display]"),
        ("let items: array[Display, 2] = ![Box(1), Tag('z')]", "array[Display, 2]"),
        ("show([Tag('a'), Box(2), Tag('b')])", "list[Display]"),
        ("return [Box(1), Tag('z')]", "list[Display]"),
    ],
)
def test_literal_of_different_classes_takes_declared_protocol_element(statement: str, literal_type: str) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    returns = "list[Display]" if statement.startswith("return") else "None"
    ast = Parser(
        Lexer(
            "protocol-regressions.sl", f"{DISPLAY_CLASSES}\nfn build() -> {returns}:\n    {statement}\n".splitlines()
        ).tokenize()
    ).parse()
    result = SemanticAnalyzer(ast).analyze()

    literal = next(
        node
        for kind in (ASTType.LIST_LITERAL, ASTType.SET_LITERAL, ASTType.MAP_LITERAL, ASTType.ARRAY_LITERAL)
        for node in find_all(result["body"][-1], kind)
    )
    assert str(result["node_types"][id(literal)]) == literal_type


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("[Box(1), Plain()]", "Protocol 'Display' requires method 'display'"),
        ("[Box(1), 5]", "Type 'int32' does not conform to protocol 'Display'"),
    ],
)
def test_literal_of_different_classes_checks_each_against_protocol(value: str, message: str) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    ast = Parser(
        Lexer(
            "protocol-regressions.sl",
            f"{DISPLAY_CLASSES}\nfn main() -> None:\n    let items: list[Display] = {value}\n".splitlines(),
        ).tokenize()
    ).parse()

    with pytest.RaisesGroup(pytest.RaisesExc(SemanticError, check=lambda error: error.message == message)):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    "statement",
    [
        "let value: Option[Labeled] = Tag { label: 'a' }",
        "show(Tag { label: 'a' })",
        "let value: Option[Labeled] = None\n            value := Tag { label: 'a' }",
    ],
)
def test_record_converts_to_an_optional_protocol(statement: str) -> None:
    # Coverage program: docs/examples/03-advanced/15b-generic-records-as-protocol-values.sl
    ast = parse_source(
        f"""
        protocol Labeled:
            label: string

        record Tag:
            label: string

        fn show(value: Option[Labeled]) -> None:
            return None

        fn main() -> None:
            {statement}
        """
    )

    SemanticAnalyzer(ast).analyze()


def test_optional_protocol_still_checks_conformance() -> None:
    ast = parse_source(
        """
        protocol Labeled:
            label: string

        record Point:
            x: int32

        fn main() -> None:
            let value: Option[Labeled] = Point { x: 1 }
        """
    )

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()

    assert "Protocol 'Labeled' requires field 'label'" in str(error.value.exceptions[0])
