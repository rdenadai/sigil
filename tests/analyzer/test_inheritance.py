import pytest
from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    return SemanticAnalyzer(Parser(Lexer("inheritance.sl", dedent(source).splitlines()).tokenize()).parse()).analyze()


def test_classes_use_c3_method_resolution_order() -> None:
    result = analyze(
        """
        class A:
            value: int32 = 0
        class B(A):
            value: int32 = 0
        class C(A):
            value: int32 = 0
        class D(B, C):
            value: int32 = 0
        """
    )

    d_symbol = result["symbols"]["D"]
    assert d_symbol.mro == ("D", "B", "C", "A")


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("class Child(Missing):\n    value: int32 = 0", "Unknown base class"),
        ("class A(B):\n    value: int32 = 0\nclass B(A):\n    value: int32 = 0", "Inheritance cycle"),
        (
            "class X:\n    value: int32 = 0\nclass Y:\n    value: int32 = 0\nclass A(X, Y):\n    value: int32 = 0\nclass B(Y, X):\n    value: int32 = 0\nclass C(A, B):\n    value: int32 = 0",
            "Inconsistent method resolution",
        ),
    ],
)
def test_invalid_inheritance_is_rejected(source: str, message: str) -> None:
    with pytest.raises(Exception) as error:
        analyze(source)

    assert message in str(error.value)
