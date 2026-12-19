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
            fn get(self, index: int32) -> T:
                ...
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


def test_class_conforms_to_protocol_with_inferred_associated_type() -> None:
    result = analyze(
        """
        protocol SizedValue:
            type Value
            value: Value
            fn get(self) -> Value:
                ...

        class Box:
            value: int32 = 0

            fn get(self) -> int32:
                return self.value
        """
    )

    assert result["diagnostics"] == []


def test_class_before_protocol_is_not_registered_from_empty_protocol() -> None:
    result = analyze(
        """
        class Box:
            value: int32 = 0

        protocol SizedValue:
            value: int32
            fn get(self) -> int32:
                ...
        """
    )

    assert "SizedValue" not in result["symbols"]["Box"].protocol_implementations


def test_protocol_associated_type_can_be_bound_at_use_site() -> None:
    result = analyze(
        """
        protocol SizedValue:
            type Value
            value: Value

        class Box:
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


def test_protocol_use_rejects_read_only_field_conformance() -> None:
    rejects(
        """
        protocol Counter:
            value: int32

        class ReadOnlyCounter:
            const value: int32 = 0

        fn read(value: Counter) -> int32:
            return value.value

        fn main() -> None:
            read(ReadOnlyCounter())
        """,
        "Protocol 'Counter' field 'value' must be mutable",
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


def test_generic_associated_protocol_is_not_implicitly_registered() -> None:
    result = analyze(
        """
        protocol Producer[T]:
            type Item
            fn get(self) -> Item:
                ...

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
            fn get(self) -> Item:
                ...
            fn reset(self) -> None:
                ...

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
            fn get(self) -> Item:
                ...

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
        "Protocol 'Producer' method 'get' has incompatible signature",
    )


def test_protocol_annotation_accepts_named_associated_binding() -> None:
    result = analyze(
        """
        protocol Producer:
            type Value
            fn values(self) -> Value:
                ...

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
            fn get(self) -> Item:
                ...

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
            fn get(self) -> Item:
                ...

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
            fn values(self) -> Value:
                ...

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
            fn get(self) -> T:
                ...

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
            fn get(self) -> T:
                ...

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


@pytest.mark.parametrize(
    "use",
    [
        "fn use(value: union[Sized, string]) -> None:\n    return",
        "fn use(value: Sized) -> None:\n    let values = [value, 'text']",
        "fn wrap[T](value: T) -> Union[T, string]:\n    return value\nfn use(value: Sized) -> None:\n    let u = wrap(value)",
    ],
)
def test_protocol_union_member_is_rejected(use: str) -> None:
    # Coverage: docs/examples/03-advanced/16-protocols.sl
    rejects("protocol Sized:\n    length: int32\n\n" + use, "has protocol member Sized")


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
            fn show(self) -> string:
                ...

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
            fn get(self) -> T:
                ...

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
            fn compare(self, other: Self) -> int32:
                ...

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
            fn get(self, value: T) -> T:
                ...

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
            fn compare(self, other: Self) -> int32:
                ...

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
            fn get(self) -> T:
                ...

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
            fn compare(self, other: Self) -> int32:
                ...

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
            fn compare(self, other: Self) -> Self:
                ...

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
            fn clone(self) -> Option[Self]:
                ...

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
            fn apply(self, operation: Callable[Value, Value]) -> Option[Value]:
                ...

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
            fn merge(self, values: list[Self]) -> Self:
                ...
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
            fn apply(self, operation: Callable[Self, Self]) -> Self:
                ...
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
            fn compare(self, other: Self) -> int32:
                ...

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
            fn compare(self, other: Self) -> Self:
                ...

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
            fn get(self, index: int32) -> T:
                ...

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
            fn show(self) -> string:
                ...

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


@pytest.mark.parametrize(
    ("literal", "advice"),
    [
        ("[n, Pet { name: 'b' }]", "Annotate the list as list[Named]"),
        ("{n, Pet { name: 'b' }}", "Annotate the set as set[Named]"),
        ("[n, Pet { name: 'b' }, 1]", "int32 does not satisfy Named, so leave it out of the list"),
    ],
)
def test_protocol_union_from_a_literal_suggests_what_can_compile(literal: str, advice: str) -> None:
    source = (
        "protocol Named:\n    name: string\n\nrecord Pet:\n    name: string\n\n"
        f"fn main() -> None:\n    let n: Named = Pet {{ name: 'a' }}\n    let xs = {literal}\n"
    )
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert [item.help for item in error.value.exceptions] == [
        f"{advice}, or use the record or class types themselves as union members"
    ]


MEMBERSHIP_HEADER = """protocol Named:
    name: string

record Pet:
    name: string

record Rock:
    weight: int32

class User:
    name: string = 'u'

fn main() -> None:
    let n: Named = Pet { name: 'a' }
    let r: { name: string, ... } = Pet { name: 'a' }
    let ns: list[Named] = [n]
    let rs: list[{ name: string, ... }] = [r]
    let ss: set[Named] = {n}
"""


@pytest.mark.parametrize(
    "line",
    [
        "print(ns.contains(n))",
        "print(rs.contains(r))",
        "print(ss.contains(Pet { name: 'a' }))",
        "print(Pet { name: 'a' } in ss)",
        "print(Pet { name: 'a' } not in ns)",
        "print(Pet { name: 'a' } in rs)",
        "print(User() in ns)",
        "print(1)\n\nfn g[T: Named](x: T, ns: list[Named]) -> bool:\n    return x in ns and ns.contains(x)",
    ],
)
def test_protocol_and_row_membership_forms_agree(line: str) -> None:
    # Coverage: docs/examples/03-advanced/16-protocols.sl
    assert analyze(MEMBERSHIP_HEADER + "    " + line + "\n")["diagnostics"] == []


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("print(Rock { weight: 1 } in ss)", "Protocol 'Named' requires field 'name'"),
        ("print(User() in rs)", "it is a class"),
        ("print(1 in ns)", "Cannot check membership of int32 in list[Named]"),
        ("print(1)\n\nfn g[T](x: T, ns: list[Named]) -> bool:\n    return x in ns", "Cannot check membership of T"),
    ],
)
def test_protocol_membership_needle_must_conform(line: str, message: str) -> None:
    rejects(MEMBERSHIP_HEADER + "    " + line + "\n", message)


@pytest.mark.parametrize(
    ("requirement", "member", "kind"),
    [
        ("shape: Shape", "pub shape: Square = Square()", "field 'shape'"),
        ("fn get(self) -> Shape:\n        ...", "pub fn get(self) -> Square:\n        return Square()", "method 'get'"),
        (
            "fn get(self, shape: Shape) -> int32:\n        ...",
            "pub fn get(self, shape: Square) -> int32:\n        return 1",
            "method 'get'",
        ),
    ],
)
def test_a_class_does_not_stand_for_a_protocol_inside_a_member(requirement: str, member: str, kind: str) -> None:
    rejects(
        f"""protocol Shape:
    fn sides(self) -> int32:
        ...

protocol Holder:
    {requirement}

class Square:
    pub fn sides(self) -> int32:
        return 4

class Box:
    {member}

fn main() -> None:
    let holder: Holder = Box()
""",
        f"Protocol 'Holder' {kind} has incompatible",
    )
