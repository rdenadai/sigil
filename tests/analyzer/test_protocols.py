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


def test_protocol_associated_types_preserve_declaration_order() -> None:
    result = analyze(
        """
        protocol Pair:
            type Key
            type Value
            first: Key
            second: Value
        """
    )

    assert result["symbols"]["Pair"].associated_types == ("Key", "Value")


def test_class_implements_protocol_with_inferred_associated_type() -> None:
    result = analyze(
        """
        protocol SizedValue:
            type Value
            value: Value
            fn get(self) -> Value

        class Box:
            implements SizedValue
            value: int32 = 0

            fn get(self) -> int32:
                return self.value
        """
    )

    assert result["diagnostics"] == []


def test_class_implements_protocol_accepts_explicit_associated_binding() -> None:
    result = analyze(
        """
        protocol SizedValue:
            type Value
            value: Value

        class Box:
            implements SizedValue[Value=int32]
            value: int32 = 0
        """
    )

    assert result["diagnostics"] == []


def test_protocol_fields_are_writable_requirements() -> None:
    result = analyze(
        """
        protocol Counter:
            value: int32
        """
    )

    assert result["symbols"]["Counter"].attributes["value"].is_mutable is True


def test_class_implements_protocol_rejects_const_field_for_writable_requirement() -> None:
    rejects(
        """
        protocol Counter:
            value: int32

        class Box:
            implements Counter
            const value: int32 = 0
        """,
        "Protocol 'Counter' field 'value' must be mutable",
    )


def test_class_implements_protocol_rejects_duplicate_associated_bindings() -> None:
    rejects(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item

        class Box:
            implements Producer[Item=int32, Item=string]
            fn get(self) -> int32:
                return 1
        """,
        "Duplicate associated type binding 'Item'",
    )


def test_duplicate_protocol_implementations_are_rejected() -> None:
    rejects(
        """
        protocol Marker:
            type Item

        class Box:
            implements Marker[Item=int32], Marker[Item=string]
        """,
        "Protocol 'Marker' is implemented more than once",
    )


def test_protocol_annotation_rejects_duplicate_associated_bindings() -> None:
    rejects(
        """
        protocol Producer:
            type Item

        fn read(value: Producer[Item=int32, Item=string]) -> None:
            return
        """,
        "Duplicate associated type binding 'Item'",
    )


def test_protocol_annotation_rejects_unknown_associated_type_binding() -> None:
    rejects(
        """
        protocol Producer:
            type Item

        fn read(value: Producer[Missing=int32]) -> None:
            return
        """,
        "Unknown associated type 'Missing' on protocol 'Producer'",
    )


def test_protocol_rejects_duplicate_associated_type_declarations() -> None:
    rejects(
        """
        protocol Producer:
            type Item
            type Item
        """,
        "Duplicate associated type 'Item'",
    )


def test_associated_bindings_are_canonicalized_by_protocol_order() -> None:
    result = analyze(
        """
        protocol Pair:
            type Left
            type Right
            left: Left
            right: Right

        class Box:
            left: int32 = 1
            right: string = 'ok'

        fn read(value: Pair[Right=string, Left=int32]) -> int32:
            return value.left

        fn main() -> int32:
            return read(Box())
        """
    )

    assert result["symbols"]["Box"].protocol_implementations["Pair"].associated_bindings == (
        ("Left", "int32"),
        ("Right", "string"),
    )


def test_protocol_annotation_rejects_unknown_type_arguments() -> None:
    rejects(
        """
        protocol Container[T]:
            value: T

        fn read(value: Container[Missing]) -> None:
            return
        """,
        "Unknown type 'Missing'",
    )


def test_implements_rejects_unknown_type_arguments() -> None:
    rejects(
        """
        protocol Marker[T]:
            value: T

        class Box:
            implements Marker[Missing]
        """,
        "Unknown type 'Missing'",
    )


def test_implements_rejects_unknown_associated_type_binding() -> None:
    rejects(
        """
        protocol Producer:
            type Item

        class Box:
            implements Producer[Item=Missing]
        """,
        "Unknown type 'Missing'",
    )


def test_generic_associated_protocol_is_not_implicitly_registered() -> None:
    result = analyze(
        """
        protocol Producer[T]:
            type Item
            fn get(self) -> Item

        class Box:
            fn get(self) -> int32:
                return 1
        """
    )

    assert "Producer" not in result["symbols"]["Box"].protocol_implementations


def test_protocol_self_field_is_rejected_with_source_location() -> None:
    rejects(
        """
        protocol Link:
            next: Self
        """,
        "uses unsupported nested Self type",
    )


def test_partial_structural_match_does_not_register_protocol_implementation() -> None:
    result = analyze(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item
            fn reset(self) -> None

        class Broken:
            fn get(self) -> int32:
                return 1
        """
    )

    assert "Producer" not in result["symbols"]["Broken"].protocol_implementations


def test_conflicting_structural_protocol_views_are_rejected() -> None:
    rejects(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item

        class Box:
            fn get(self) -> int32:
                return 1

        fn read_int(value: Producer[Item=int32]) -> int32:
            return value.get()

        fn read_string(value: Producer[Item=string]) -> string:
            return value.get()

        fn main() -> int32:
            let text: string = read_string(Box())
            return read_int(Box())
        """,
        "conflicting associated type bindings",
    )


def test_class_implements_protocol_requires_binding_when_associated_type_is_ambiguous() -> None:
    rejects(
        """
        protocol Pair:
            type Value
            first: Value
            second: Value

        class Box:
            implements Pair
            first: int32 = 0
            second: string = ''
        """,
        "Associated type 'Value' has conflicting inferred bindings",
    )


def test_class_implements_protocol_requires_explicit_binding_when_not_inferable() -> None:
    rejects(
        """
        protocol Marker:
            type Value

        class Box:
            implements Marker
        """,
        "requires explicit associated type binding 'Value'",
    )


def test_protocol_associated_type_is_substituted_in_generic_member() -> None:
    result = analyze(
        """
        protocol Producer:
            type Value
            fn values(self) -> list[Value]

        class Box:
            implements Producer

            fn values(self) -> list[int32]:
                return [1]
        """
    )

    assert result["diagnostics"] == []


def test_protocol_annotation_accepts_named_associated_binding() -> None:
    result = analyze(
        """
        protocol Producer:
            type Value
            fn values(self) -> Value

        class Box:
            fn values(self) -> int32:
                return 1

        fn use(value: Producer[Value=int32]) -> int32:
            return value.values()

        fn main() -> None:
            use(Box())
        """
    )

    assert result["diagnostics"] == []


def test_structural_associated_protocol_conformance_records_inferred_binding() -> None:
    result = analyze(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item

        class Box:
            fn get(self) -> int32:
                return 1

        fn read(value: Producer[Item=int32]) -> int32:
            return value.get()

        fn main() -> None:
            read(Box())
        """
    )

    implementation = result["symbols"]["Box"].protocol_implementations["Producer"]
    assert str(implementation) == "Producer[Item=int32]"
    assert implementation.associated_bindings == (("Item", "int32"),)


def test_class_records_unique_implicit_associated_protocol_implementation() -> None:
    result = analyze(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item

        class Box:
            fn get(self) -> int32:
                return 1
        """
    )

    implementation = result["symbols"]["Box"].protocol_implementations["Producer"]
    assert implementation.associated_bindings == (("Item", "int32"),)


def test_protocol_bound_accepts_named_associated_binding() -> None:
    result = analyze(
        """
        protocol Producer:
            type Value
            fn values(self) -> Value

        fn use[T: Producer[Value=int32]](value: T) -> int32:
            return value.values()

        class Box:
            fn values(self) -> int32:
                return 1

        fn main() -> None:
            use(Box())
        """
    )

    assert result["diagnostics"] == []


def test_parameterized_protocol_members_use_concrete_type_arguments() -> None:
    result = analyze(
        """
        protocol Container[T]:
            value: T
            fn get(self) -> T

        fn use(value: Container[int32]) -> int32:
            return value.get()

        class Box:
            value: int32 = 0

            fn get(self) -> int32:
                return self.value

        fn main() -> None:
            use(Box())
        """
    )

    assert result["diagnostics"] == []


def test_parameterized_protocol_fields_use_concrete_type_arguments() -> None:
    result = analyze(
        """
        protocol Container[T]:
            value: T

        fn use(value: Container[int32]) -> int32:
            return value.value

        class Box:
            value: int32 = 0

        fn main() -> None:
            use(Box())
        """
    )

    assert result["diagnostics"] == []


def test_parameterized_protocol_rejects_mismatched_implementation_arguments() -> None:
    rejects(
        """
        protocol Container[T]:
            fn get(self) -> T

        class Box[T]:
            fn get(self) -> string:
                return 'value'

        fn use(value: Container[int32]) -> None:
            return

        fn main() -> None:
            let value: Container[int32] = Box[string]()
        """,
        "Protocol 'Container' method 'get' has incompatible signature",
    )


def test_protocol_union_checks_non_protocol_alternatives() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        fn use(value: union[Sized, string]) -> None:
            return

        fn main() -> None:
            use('value')
        """
    )

    assert result["diagnostics"] == []


def test_invalid_bounds_are_rejected_when_function_is_declared() -> None:
    rejects(
        "fn unused[T: Missing](value: T) -> None:\n    return",
        "Unknown protocol bound 'Missing'",
    )


def test_method_type_parameter_shadows_class_type_parameter() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        protocol Display:
            fn show(self) -> string

        class Box[T: Sized]:
            fn format[T: Display](value: T) -> string:
                return value.show()
        """
    )

    assert result["diagnostics"] == []


def test_bounded_protocol_member_access_through_class_field() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Holder[T: Sized]:
            value: T

            fn read(self) -> int32:
                return self.value.length
        """
    )

    assert result["diagnostics"] == []


def test_parameterized_bound_fields_use_concrete_type_arguments() -> None:
    result = analyze(
        """
        protocol Container[T]:
            value: T

        fn read[U: Container[int32]](value: U) -> int32:
            return value.value

        class Box:
            value: int32 = 0

        fn main() -> None:
            read[Box](Box())
        """
    )

    assert result["diagnostics"] == []


def test_bounded_type_parameter_can_forward_through_generic_base() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Base[T: Sized]:
            value: T

        class Child[U: Sized](Base[U]):
            pass
        """
    )

    assert result["diagnostics"] == []


def test_duplicate_protocol_type_parameters_are_rejected() -> None:
    rejects(
        "protocol Pair[T, T]:\n    value: T",
        "Duplicate type parameter 'T'",
    )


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


def test_bare_generic_protocol_bound_reports_arity_error() -> None:
    rejects(
        """
        protocol Container[T]:
            fn get(self) -> T

        class Box:
            fn get(self) -> int32:
                return 0

        fn use[U: Container](value: U) -> None:
            return

        fn main() -> None:
            use[Box](Box())
        """,
        "Generic protocol bound 'Container' expects 1 argument(s), got 0",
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


def test_protocol_self_is_substituted_inside_option_return() -> None:
    result = analyze(
        """
        protocol Clonable:
            fn clone(self) -> Option[Self]

        class Number:
            fn clone(self) -> Option[Self]:
                return self

        fn use(value: Clonable) -> None:
            return

        fn main() -> None:
            use(Number())
        """
    )

    assert result["diagnostics"] == []


def test_protocol_associated_type_substitutions_survive_callable_and_option_wrappers() -> None:
    result = analyze(
        """
        protocol Transformer:
            type Value
            fn apply(self, operation: Callable[Value, Value]) -> Option[Value]

        class Number:
            fn apply(self, operation: Callable[int32, int32]) -> Option[int32]:
                return operation(1)

        fn use(value: Transformer[Value=int32]) -> None:
            return

        fn main() -> None:
            use(Number())
        """
    )

    assert result["diagnostics"] == []


def test_protocol_rejects_collection_self_in_method_signature() -> None:
    rejects(
        """
        protocol Batch:
            fn merge(self, values: list[Self]) -> Self
        """,
        "Protocol 'Batch' method 'merge' uses unsupported nested Self type 'list[Self]'",
    )


def test_protocol_rejects_collection_self_in_field() -> None:
    rejects(
        """
        protocol Batch:
            values: list[Self]
        """,
        "Protocol 'Batch' field 'values' uses unsupported nested Self type 'list[Self]'",
    )


def test_protocol_rejects_callable_self_in_method_signature() -> None:
    rejects(
        """
        protocol Transformer:
            fn apply(self, operation: Callable[Self, Self]) -> Self
        """,
        "Protocol 'Transformer' method 'apply' uses unsupported nested Self type 'Callable[Self, Self]'",
    )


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


def test_parameterized_protocol_bound_is_supported() -> None:
    result = analyze(
        """
        protocol Container[T]:
            fn get(self, index: int32) -> T

        class Box:
            fn get(self, index: int32) -> int32:
                return 0

        fn use[T: Container[int32]](value: T) -> int32:
            return value.get(0)

        fn main() -> None:
            use[Box](Box())
        """
    )

    assert result["diagnostics"] == []


def test_bounded_generic_method_accepts_forwarded_compatible_bound() -> None:
    result = analyze(
        """
        protocol Display:
            fn show(self) -> string

        class Box:
            fn show(self) -> string:
                return ''

        fn inner[U: Display](value: U) -> string:
            return value.show()

        fn outer[T: Display](value: T) -> string:
            return inner[T](value)
        """
    )

    assert result["diagnostics"] == []


def test_structural_protocol_conformance_is_checked_inside_nested_targets() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 0

        fn use_list(value: list[Sized]) -> None:
            return

        fn use_map(value: map[string, Sized]) -> None:
            return

        fn use_option(value: option[Sized]) -> None:
            return

        fn use_tuple(value: tuple[Sized, int32]) -> None:
            return

        fn use_union(value: union[Sized, string]) -> None:
            return

        fn use_result(value: result[Sized, string]) -> None:
            return

        fn main() -> None:
            let boxes: list[Box] = [Box()]
            let mapped: map[string, Box] = {'box': Box()}
            let maybe: option[Box] = Box()
            let pair: tuple[Box, int32] = (Box(), 0)
            use_list(boxes)
            use_map(mapped)
            use_option(maybe)
            use_tuple(pair)
            use_union(Box())
            use_result(Ok(Box()))
        """
    )

    assert result["diagnostics"] == []


def test_protocol_typed_receiver_exposes_members_and_validates_callers() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 0

        fn read(value: Sized) -> int32:
            return value.length

        fn main() -> None:
            read(Box())
        """
    )

    assert result["diagnostics"] == []


def test_generic_class_bound_is_checked_in_annotation() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Holder[T: Sized]:
            value: T

        class Empty:
            value: int32 = 0

        fn use(value: Holder[Empty]) -> None:
            return
        """,
        "Protocol 'Sized' requires field 'length'",
    )
