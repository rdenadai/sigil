from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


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
