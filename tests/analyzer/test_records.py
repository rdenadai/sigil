import json
import subprocess
import sys
from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import GenericType, INT32, INT64, STRING
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("records.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str) -> None:
    with pytest.raises(Exception) as error:
        analyze(source)
    assert text in "\n".join(map(str, getattr(error.value, "exceptions", (error.value,))))


def test_record_fields_and_defaults_are_registered() -> None:
    result = analyze("""
        record Pair[T]:
            first: T
            second: int32 = 0
    """)

    pair = result["symbols"]["Pair"]
    assert pair.type_parameters == ("T",)
    assert str(pair.fields["first"].type) == "T"
    assert str(pair.fields["second"].type) == "int32"
    assert pair.fields["second"].value == "0"
    assert pair.fields["first"].is_mutable is False


def test_named_record_literal_checks_fields_and_specializes_type() -> None:
    result = analyze("""
        record Pair[T]:
            first: T
            second: T

        fn main() -> None:
            let pair = Pair[int32] { first: 1, second: 2 }
    """)

    literal = result["body"][1].children[0].children[0]
    assert result["node_types"][id(literal)] == GenericType(result["symbols"]["Pair"].type, (INT32,))


def test_record_literal_infers_generic_arguments_from_fields() -> None:
    result = analyze("""
        record Pair[T]:
            first: T
            second: T

        fn main() -> None:
            let pair = Pair { first: 1, second: 2 }
    """)

    literal = result["body"][1].children[0].children[0]
    assert literal.metadata["resolved_type_arguments"] == (INT32,)


@pytest.mark.parametrize(
    "binding",
    [
        "let pair = Pair[int64] { tag: 't', first: 1, second: 2 }",
        "let pair: Pair[int64] = Pair { tag: 't', first: 1, second: 2 }",
    ],
)
def test_record_literal_explicit_type_arguments_win_over_literals(binding: str) -> None:
    result = analyze(f"""
        record Pair[T]:
            tag: string
            first: T
            second: T

        fn main() -> None:
            {binding}
    """)

    literal = result["body"][1].children[0].children[0]
    assert literal.metadata["resolved_type_arguments"] == (INT64,)


@pytest.mark.parametrize(
    "program",
    [
        "fn h[U](y: Box[U]) -> U:\n    return y.item\n\nfn main() -> None:\n    print(h(Box { item: 2 }))",
        "fn swap[A, B](p: Pair[A, B]) -> Pair[B, A]:\n    return Pair { a: p.b, b: p.a }",
    ],
)
def test_record_literal_infers_through_generic_expected_type(program: str) -> None:
    analyze("record Box[T]:\n    item: T\n\nrecord Pair[A, B]:\n    a: A\n    b: B\n\n" + program)


def test_record_literal_explicit_type_arguments_still_check_fields() -> None:
    rejects(
        "record Pair[T]:\n    first: T\n\nfn main() -> None:\n    let pair = Pair[int64] { first: 'x' }",
        "Cannot assign string to int64",
    )


def test_record_literal_uses_default_fields() -> None:
    analyze("""
        record Point:
            x: int32
            y: int32 = 0

        fn main() -> None:
            let point = Point { x: 1 }
    """)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("record Point:\n    x: int32\n\nfn main() -> None:\n    let point = Point { }", "Missing required field 'x'"),
        (
            "record Point:\n    x: int32\n\nfn main() -> None:\n    let point = Point { x: 1, z: 2 }",
            "Unknown field 'z'",
        ),
        (
            "record Point:\n    x: int32\n\nfn main() -> None:\n    let point = Point { x: 1, x: 2 }",
            "Duplicate field 'x'",
        ),
        (
            "record Pair[T]:\n    first: T\n\nfn main() -> None:\n    let pair = Pair[int32, int32] { first: 1 }",
            "Record 'Pair' expects 1 type argument(s), got 2",
        ),
    ],
)
def test_record_literal_rejects_invalid_fields_and_arity(source: str, message: str) -> None:
    rejects(source, message)


def test_record_fields_are_immutable() -> None:
    rejects(
        """
        record Point:
            x: int32

        fn main() -> None:
            let point = Point { x: 1 }
            point.x = 2
    """,
        "Cannot assign to immutable record field 'x'",
    )


def test_generic_record_default_cannot_depend_on_type_parameter() -> None:
    rejects(
        """
        record Box[T]:
            value: T = 0
        """,
        "Generic record field default",
    )


def test_record_literal_uses_expected_type_for_generic_inference() -> None:
    result = analyze(
        """
        record Box[T]:
            value: T

        fn main() -> None:
            let box: Box[string] = Box { value: 'ok' }
        """
    )

    literal = result["body"][1].children[0].children[0]
    assert literal.metadata["resolved_type_arguments"] == (STRING,)


def test_record_annotation_validates_generic_bounds() -> None:
    rejects(
        """
        protocol Sized:
            fn size(self) -> int32:
                ...

        record Box[T: Sized]:
            value: T

        fn main() -> None:
            let box: Box[int32] = Box[int32] { value: 1 }
        """,
        "does not conform to protocol 'Sized'",
    )


def test_record_rejects_recursive_fields() -> None:
    rejects(
        """
        record Node:
            next: Node
        """,
        "Recursive record field",
    )


def test_record_cycle_check_ignores_phantom_generic_arguments() -> None:
    result = analyze(
        """
        record Marker[T]:
            tag: int32

        record Container:
            marker: Marker[Container]
        """
    )

    assert result["diagnostics"] == []


def test_record_cycle_check_substitutes_generic_fields() -> None:
    rejects(
        """
        record Box[T]:
            value: T

        record Container:
            value: Box[Container]
        """,
        "Recursive record field",
    )


def test_a_record_that_grows_in_its_field_is_rejected_where_it_is_used() -> None:
    rejects(
        """
        record Node[T]:
            value: T
            next: Node[Node[T]]

        fn count(items: list[Node[int32]]) -> int64:
            return len(items)
        """,
        "Recursive record field",
    )


def test_record_rejects_generic_recursive_fields_that_are_used() -> None:
    rejects(
        """
        record Node[T]:
            value: T
            next: list[Node[T]]

        fn main() -> None:
            let end: list[Node[int32]] = []
            let node = Node { value: 1, next: end }
        """,
        "Recursive record field",
    )


def test_class_rejects_recursive_fields() -> None:
    rejects(
        """
        class Node:
            next: Node

        fn main(node: Node) -> None:
            let values: tuple[Node, ...] = (node,)
        """,
        "Recursive class field",
    )


def test_collections_hold_objects_of_recursive_classes() -> None:
    for collection_declaration in (
        "let values: list[Node] = []",
        "let values: set[Node] = {}",
        "let values: map[string, Node] = {}",
        "let values: array[Node, 0] = ![]",
    ):
        result = analyze(
            f"""
            class Node:
                next: Option[Node]
                kids: list[Node]

            fn main() -> None:
                {collection_declaration}
            """
        )
        assert result["diagnostics"] == []


def test_a_tuple_inside_a_collection_rejects_recursive_classes() -> None:
    rejects(
        """
        class Node:
            next: Option[Node]

        fn main() -> None:
            let values: list[tuple[Node, int32]] = []
        """,
        "Recursive class field",
    )


def test_class_snapshot_cycle_check_ignores_phantom_type_arguments() -> None:
    result = analyze(
        """
        class Node:
            next: Option[Node]

        class Marker[T]:
            tag: int32

        fn main() -> None:
            let values: list[tuple[Marker[Node], int32]] = []
        """
    )

    assert result["diagnostics"] == []


def test_class_snapshot_cycle_check_substitutes_generic_fields() -> None:
    rejects(
        """
        class Node:
            next: Option[Node]

        class Box[T]:
            value: T

        fn main() -> None:
            let values: list[tuple[Box[Node], int32]] = []
        """,
        "Recursive class field",
    )


def test_class_snapshot_cycle_check_substitutes_inherited_generic_fields() -> None:
    rejects(
        """
        class Node:
            next: Option[Node]

        class Base[T]:
            value: T

        class Child[U](Base[U]):
            tag: int32

        fn main() -> None:
            let values: list[tuple[Child[Node], int32]] = []
        """,
        "Recursive class field",
    )


def test_class_snapshot_cycle_check_allows_finite_nested_generic_records() -> None:
    result = analyze(
        """
        record Box[T]:
            value: T

        class Holder:
            value: Box[Box[int32]]

        fn main() -> None:
            let values: list[Holder] = []
        """
    )

    assert result["diagnostics"] == []


def test_record_rejects_untyped_field_without_default() -> None:
    rejects(
        """
        record Invalid:
            value
        """,
        "requires a type or default value",
    )


def test_record_rejects_union_with_forbidden_value() -> None:
    rejects(
        """
        record Invalid:
            value: union[Callable[int32, int32], int32]
        """,
        "cannot hold a member of type",
    )


def test_record_accepts_supported_union_fields() -> None:
    result = analyze(
        """
        record Valid:
            value: union[int32, complex]
        """
    )

    assert result["diagnostics"] == []


def test_record_accepts_float_union_payload() -> None:
    result = analyze(
        """
        record Valid:
            value: union[int32, float64]
        """
    )

    assert result["diagnostics"] == []


def test_record_accepts_record_tuple_and_option_union_members() -> None:
    result = analyze(
        """
        record Point:
            x: int32

        record Valid:
            value: union[int32, Point, tuple[int32, string], Option[Point]]
        """
    )

    assert result["diagnostics"] == []


def test_record_rejects_union_with_class_member() -> None:
    rejects(
        """
        class Counter:
            count: int32 = 0

        record Invalid:
            value: union[int32, Counter]
        """,
        "Record field cannot store unsupported value ABI",
    )


def test_record_rejects_union_with_unsupported_result_payload() -> None:
    rejects(
        """
        record Invalid:
            value: union[int32, Result[int32, int32]]
        """,
        "cannot hold a member of type",
    )


def test_generic_record_rejects_unsupported_union_inside_result() -> None:
    rejects(
        """
        record Box[T]:
            value: Result[union[int32, T], int32]

        fn take(value: Box[Result[int32, int32]]) -> None:
            return
        """,
        "Record field cannot store unsupported value ABI",
    )


def test_record_accepts_result_field() -> None:
    result = analyze(
        """
        record Valid:
            value: Result[int32, int32]
        """,
    )

    assert result["symbols"]["Valid"].fields["value"].type.name == "Result[int32, int32]"


def test_generic_record_application_accepts_nested_result() -> None:
    result = analyze(
        """
        record Box[T]:
            value: T

        fn take(value: Box[Result[int32, int32]]) -> None:
            return
        """,
    )

    assert result["symbols"]["Box"].type_parameters == ("T",)


def test_record_conforms_to_field_only_protocol() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        record Dimensions:
            length: int32

        fn read(value: Sized) -> int32:
            return value.length

        fn main() -> int32:
            return read(Dimensions { length: 4 })
        """
    )

    assert "Sized" in result["symbols"]["Dimensions"].protocol_implementations


def test_record_does_not_conform_to_method_protocol() -> None:
    rejects(
        """
        protocol Display:
            fn show(self) -> string:
                ...

        record Name:
            value: string

        fn read(value: Display) -> string:
            return value.show()

        fn main() -> None:
            read(Name { value: 'x' })
        """,
        "cannot conform to protocol 'Display' with methods",
    )


def test_generic_record_conforms_with_inferred_associated_type() -> None:
    result = analyze(
        """
        protocol Producer:
            type Item
            value: Item

        record Box[T]:
            value: T

        fn read(value: Producer[Item=int32]) -> int32:
            return value.value

        fn main() -> int32:
            return read(Box { value: 7 })
        """
    )

    implementation = result["symbols"]["Box"].protocol_implementations["Producer"]
    assert implementation.associated_bindings == (("Item", INT32),)


def test_record_protocol_conformance_rejects_missing_field() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        record Empty:
            value: int32

        fn read(value: Sized) -> int32:
            return value.length

        fn main() -> int32:
            return read(Empty { value: 1 })
        """,
        "requires field 'length'",
    )


def test_record_protocol_conformance_rejects_incompatible_field() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        record Named:
            length: string

        fn read(value: Sized) -> int32:
            return value.length

        fn main() -> int32:
            return read(Named { length: 'x' })
        """,
        "field 'length' has incompatible type",
    )


def test_generic_record_with_unhashable_field_is_not_a_map_key() -> None:
    rejects(
        """
        record Box[T]:
            items: list[T]

        fn read(values: map[Box[int32], int32]) -> int32:
            return 0
        """,
        "Map key type 'list[int32]' is not hashable",
    )


def test_record_literal_checks_explicit_type_parameter_bounds() -> None:
    rejects(
        """
        protocol Sized:
            fn size(self) -> int32:
                ...

        record Box[T: Sized]:
            value: T

        fn main() -> None:
            let box = Box[int32] { value: 1 }
        """,
        "does not conform to protocol 'Sized'",
    )


def test_record_literal_checks_inferred_type_parameter_bounds() -> None:
    rejects(
        """
        protocol Sized:
            fn size(self) -> int32:
                ...

        record Box[T: Sized]:
            value: T

        fn main() -> None:
            let box = Box { value: 1 }
        """,
        "does not conform to protocol 'Sized'",
    )


# Coverage program: docs/examples/02-intermediate/15-records.sl
@pytest.mark.parametrize(
    "source",
    [
        """
        let point = Point { x: 1 }
        record Point:
            x: int32
        """,
        """
        record Outer:
            inner: Inner = Inner { x: 1 }
        record Inner:
            x: int32
        """,
        """
        fn make() -> Point:
            return Point { x: 1 }
        record Point:
            x: int32
        fn main() -> int32:
            return make().x
        """,
    ],
    ids=["top-level-value", "field-default", "function-body"],
)
def test_record_can_be_used_before_its_declaration(source: str) -> None:
    result = analyze(source)

    record = result["symbols"].get("Point") or result["symbols"]["Inner"]
    assert record.fields["x"].type == INT32


def test_record_used_before_its_declaration_still_checks_fields() -> None:
    rejects(
        """
        let point = Point { x: 'bad' }
        record Point:
            x: int32
        """,
        "Cannot assign string to int32",
    )


def test_a_dotted_name_in_a_record_literal_has_its_own_code(tmp_path) -> None:
    (tmp_path / "geo.sl").write_text("export record Point:\n    x: int32\n")
    program = tmp_path / "main.sl"
    program.write_text("import geo\n\nfn main() -> None:\n    let _ = geo.Point { x: 1 }\n")

    result = subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--check", "--format=json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    codes = [each["code"] for each in json.loads(result.stdout)["diagnostics"]]
    assert result.returncode != 0 and codes == ["E0438"], result.stdout
