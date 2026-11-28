from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("protocol-regressions.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_rejects_unbound_nested_associated_type_on_protocol_member() -> None:
    with pytest.raises(Exception):
        analyze(
            """
            protocol Producer:
                type Item
                fn values(self) -> list[Item]:
                    ...

            fn use(value: Producer) -> None:
                value.values()
            """
        )


def test_rejects_named_binding_on_generic_class() -> None:
    with pytest.raises(Exception):
        analyze(
            """
            class Box[T]:
                value: T

            fn use(value: Box[int32, Item=string]) -> None:
                return
            """
        )


def test_rejects_associated_type_shadowing_protocol_parameter() -> None:
    with pytest.raises(Exception):
        analyze(
            """
            protocol Invalid[T]:
                type T
                fn get(self) -> T:
                    ...
            """
        )
