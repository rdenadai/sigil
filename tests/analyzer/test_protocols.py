from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("protocols.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str) -> None:
    with pytest.raises(Exception) as error:
        analyze(source)
    assert text in str(error.value)


def test_protocol_is_registered_with_generic_signature_requirements() -> None:
    result = analyze(
        """
        protocol Container[T]:
            length: int32
            fn get(self, index: int32) -> T
        """
    )

    protocol = result["symbols"]["Container"]
    assert protocol.type_parameters == ("T",)
    assert protocol.attributes["length"].type == "int32"
    assert protocol.methods["get"].type.parameters[1] == "int32"
    assert protocol.methods["get"].type.returns == "T"


def test_class_structurally_conforms_to_protocol() -> None:
    result = analyze(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> int32

        class Number:
            fn compare(self, other: Self) -> int32:
                return 0

        fn use(value: Comparable) -> None:
            return

        fn main() -> None:
            use(Number())
        """
    )

    assert result["diagnostics"] == []


def test_generic_protocol_conformance_matches_class_type_arguments() -> None:
    result = analyze(
        """
        protocol Container[T]:
            fn get(self) -> T

        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn get(self) -> T:
                return self.value

        fn use(value: Container[int32]) -> None:
            return

        fn main() -> None:
            use(Box[int32](1))
        """
    )

    assert result["diagnostics"] == []


def test_protocol_conformance_requires_declared_field() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Empty:
            fn new():
                return self

        fn use(value: Sized) -> None:
            return

        fn main() -> None:
            use(Empty())
        """,
        "Protocol 'Sized' requires field 'length'",
    )


def test_protocol_conformance_requires_declared_method() -> None:
    rejects(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> int32

        class Number:
            fn new():
                return self

        fn use(value: Comparable) -> None:
            return

        fn main() -> None:
            use(Number())
        """,
        "Protocol 'Comparable' requires method 'compare'",
    )


def test_protocol_self_resolves_to_implementing_class() -> None:
    result = analyze(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> Self

        class Number:
            fn compare(self, other: Self) -> Self:
                return self

        fn use(value: Comparable) -> None:
            return

        fn main() -> None:
            use(Number())
        """
    )

    assert result["diagnostics"] == []
