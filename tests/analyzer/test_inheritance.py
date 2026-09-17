import pytest
from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import GenericType, INT32, TypeParameterType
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


def test_generic_base_substitution_reaches_inherited_fields() -> None:
    result = analyze(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        class IntBox(Box[int32]):
            fn new(value: int32):
                super(value=value)

        fn main() -> None:
            let box: IntBox = IntBox(42)
            let value: int32 = box.value
        """
    )

    assert result["diagnostics"] == []


def test_generic_base_substitution_reaches_inherited_methods() -> None:
    result = analyze(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn get(self, value: T) -> T:
                return value

        class IntBox(Box[int32]):
            fn new(value: int32):
                super(value=value)

        fn main() -> None:
            let box: IntBox = IntBox(42)
            let value: int32 = box.get(1)
        """
    )

    assert result["diagnostics"] == []


def test_generic_base_substitution_validates_overrides() -> None:
    result = analyze(
        """
        class Box[T]:
            value: T

            fn get(self) -> T:
                return self.value

        class IntBox(Box[int32]):
            override fn get(self) -> int32:
                return 1
        """
    )

    assert result["diagnostics"] == []


def test_c3_mro_orders_diamond_inheritance() -> None:
    result = analyze(
        """
        class Root:
            value: int32 = 0
        class Left(Root):
            value: int32 = 0
        class Right(Root):
            value: int32 = 0
        class Diamond(Left, Right):
            value: int32 = 0
        """
    )

    assert result["symbols"]["Diamond"].mro == ("Diamond", "Left", "Right", "Root")


def test_generic_inheritance_resolves_base_type_and_substitution() -> None:
    result = analyze(
        """
        class Base[T]:
            value: T
        class Child[T](Base[T]):
            value: T
        """
    )

    child = result["symbols"]["Child"]
    assert child.bases == ("Base",)
    assert child.mro == ("Child", "Base")
    assert child.base_types == (GenericType(result["symbols"]["Base"].type, (TypeParameterType("T"),)),)
    assert child.base_substitutions == ({"T": TypeParameterType("T")},)


def test_concrete_generic_inheritance_stores_concrete_substitution() -> None:
    result = analyze(
        """
        class Base[T]:
            value: T
        class IntChild(Base[int32]):
            other: int32
        """
    )

    child = result["symbols"]["IntChild"]
    assert child.base_types == (GenericType(result["symbols"]["Base"].type, (INT32,)),)
    assert child.base_substitutions == ({"T": INT32},)


def test_generic_inheritance_composes_substitution_through_mro() -> None:
    result = analyze(
        """
        class Base[T]:
            value: T

            fn get(self) -> T:
                return self.value

        class Child[U](Base[U]):
            pass

        class IntChild(Child[int32]):
            pass
        """
    )

    assert result["diagnostics"] == []


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("class Child[U](Missing[U]):\n    value: U", "Unknown base class 'Missing'"),
        (
            "class Base[T, U]:\n    value: T\nclass Child(Base[int32]):\n    value: int32",
            "Generic base 'Base' expects 2 argument(s), got 1",
        ),
        (
            "class Base[T]:\n    value: T\nclass Child(Base[U]):\n    value: int32",
            "Unknown type 'U'",
        ),
    ],
)
def test_generic_inheritance_validates_base_types(source: str, message: str) -> None:
    with pytest.raises(Exception) as error:
        analyze(source)

    assert message in str(error.value)


def test_c3_rejects_inconsistent_hierarchy() -> None:
    with pytest.raises(Exception) as error:
        analyze(
            """
            class X:
                value: int32 = 0
            class Y:
                value: int32 = 0
            class A(X, Y):
                value: int32 = 0
            class B(Y, X):
                value: int32 = 0
            class C(A, B):
                value: int32 = 0
            """
        )

    assert "Inconsistent method resolution" in str(error.value)
