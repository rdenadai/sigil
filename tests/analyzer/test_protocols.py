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


def test_bare_generic_protocol_annotation_reports_arity_error() -> None:
    rejects(
        """
        protocol Container[T]:
            value: T

        class Box:
            value: int32 = 0

        fn use(value: Container) -> None:
            return

        fn main() -> None:
            use(Box())
        """,
        "Generic type 'Container' expects 1 argument(s), got 0",
    )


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


def test_protocol_conformance_finds_inherited_members() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Base:
            length: int32 = 0

        class Child(Base):
            marker: int32 = 0

        fn use(value: Sized) -> None:
            return

        fn main() -> None:
            use(Child())
        """
    )

    assert result["diagnostics"] == []


def test_protocol_conformance_substitutes_inherited_generic_members() -> None:
    result = analyze(
        """
        protocol Container[T]:
            fn get(self, value: T) -> T

        class Base[U]:
            fn get(self, value: U) -> U:
                return value

        class Child[V](Base[V]):
            marker: int32 = 0

        fn use(value: Container[int32]) -> None:
            return

        fn main() -> None:
            use(Child[int32]())
        """
    )

    assert result["diagnostics"] == []


def test_generic_base_arguments_must_satisfy_bounds() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Base[T: Sized]:
            value: T

        class Empty:
            value: int32 = 0

        class Child(Base[Empty]):
            marker: int32 = 0
        """,
        "Protocol 'Sized' requires field 'length'",
    )


def test_protocol_conformance_rejects_nested_generic_field_mismatch() -> None:
    rejects(
        """
        protocol Container[T]:
            items: list[option[T]]

        class Wrong:
            items: list[option[string]]

            fn new(items: list[option[string]]):
                self.items = items

        fn use(value: Container[int32]) -> None:
            return

        fn main() -> None:
            use(Wrong([None]))
        """,
        "Protocol 'Container' field 'items' has incompatible type",
    )


def test_protocol_conformance_rejects_incompatible_field_signature() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Wrong:
            length: string = ''

        fn use(value: Sized) -> None:
            return

        fn main() -> None:
            use(Wrong())
        """,
        "Protocol 'Sized' field 'length' has incompatible type",
    )


def test_protocol_conformance_rejects_incompatible_method_signature() -> None:
    rejects(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> int32

        class Wrong:
            fn compare(self, other: Self) -> string:
                return ''

        fn use(value: Comparable) -> None:
            return

        fn main() -> None:
            use(Wrong())
        """,
        "Protocol 'Comparable' method 'compare' has incompatible signature",
    )


def test_generic_base_unknown_bound_is_rejected() -> None:
    rejects(
        """
        class Base[T: Missing]:
            value: T

        class Child(Base[int32]):
            marker: int32 = 0
        """,
        "Unknown protocol bound 'Missing'",
    )


def test_generic_base_non_protocol_bound_is_rejected() -> None:
    rejects(
        """
        class NotProtocol:
            value: int32 = 0

        class Base[T: NotProtocol]:
            value: T

        class Child(Base[int32]):
            marker: int32 = 0
        """,
        "Unknown protocol bound 'NotProtocol'",
    )


def test_class_bound_is_validated_when_class_is_not_instantiated() -> None:
    rejects(
        """
        class Base[T: Missing]:
            value: T
        """,
        "Unknown protocol bound 'Missing'",
    )


def test_protocol_bound_is_validated_when_protocol_is_not_instantiated() -> None:
    rejects(
        """
        protocol Base[T: Missing]:
            value: T
        """,
        "Unknown protocol bound 'Missing'",
    )


def test_protocol_non_protocol_bound_is_rejected_at_declaration() -> None:
    rejects(
        """
        class NotProtocol:
            value: int32 = 0

        protocol Base[T: NotProtocol]:
            value: T
        """,
        "Unknown protocol bound 'NotProtocol'",
    )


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


def test_bounded_generic_call_accepts_structural_protocol_argument() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 0

        fn use[T: Sized](value: T) -> int32:
            return 0

        fn main() -> None:
            use[Box](Box())
        """
    )

    assert result["diagnostics"] == []


def test_bounded_generic_class_accepts_structural_protocol_argument() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 0

        class Holder[T: Sized]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> None:
            Holder[Box](Box())
        """
    )

    assert result["diagnostics"] == []


def test_bounded_generic_call_rejects_missing_protocol_field() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Empty:
            value: int32 = 0

        fn use[T: Sized](value: T) -> None:
            return

        fn main() -> None:
            use[Empty](Empty())
        """,
        "Protocol 'Sized' requires field 'length'",
    )


def test_bounded_generic_call_rejects_missing_protocol_method() -> None:
    rejects(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> int32

        class Empty:
            value: int32 = 0

        fn use[T: Comparable](value: T) -> None:
            return

        fn main() -> None:
            use[Empty](Empty())
        """,
        "Protocol 'Comparable' requires method 'compare'",
    )


def test_bounded_generic_call_reports_generic_arity() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        fn use[T: Sized](value: T) -> None:
            return

        fn main() -> None:
            use[int32, int32](1)
        """,
        "Function 'use' expects 1 type argument(s), got 2",
    )


def test_unbounded_generic_call_remains_compatible() -> None:
    result = analyze(
        """
        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            identity[int32](1)
        """
    )

    assert result["diagnostics"] == []


def test_bounded_generic_explicit_function_value_rejects_invalid_argument() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Empty:
            value: int32 = 0

        fn use[T: Sized](value: T) -> T:
            return value

        fn main() -> None:
            let selected = use[Empty]
        """,
        "Protocol 'Sized' requires field 'length'",
    )


def test_protocol_conformance_does_not_count_inherited_protocol_only_members() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Base:
            value: int32 = 0

        class Child(Base):
            marker: int32 = 0

        fn use(value: Sized) -> None:
            return

        fn main() -> None:
            use(Child())
        """,
        "Protocol 'Sized' requires field 'length'",
    )


def test_bounded_generic_method_body_uses_protocol_members() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 1

            fn new() -> Self:
                return self

        fn read[T: Sized](value: T) -> int32:
            return value.length

        fn main() -> None:
            read[Box](Box())
        """
    )

    assert result["diagnostics"] == []


def test_bounded_generic_body_resolves_protocol_self_in_call_and_return() -> None:
    result = analyze(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> Self

        class Number:
            fn compare(self, other: Self) -> Self:
                return self

        fn use[T: Comparable](value: T) -> T:
            return value.compare(value)

        fn main() -> None:
            use[Number](Number())
        """
    )

    assert result["diagnostics"] == []


def test_generic_protocol_bound_validates_nested_type_arguments() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        protocol Container[T: Sized]:
            item: T

        class Empty:
            value: int32 = 0

        fn use(value: Container[Empty]) -> None:
            return
        """,
        "Protocol 'Sized' requires field 'length'",
    )
