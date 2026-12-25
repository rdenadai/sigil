import signal
from collections.abc import Iterator
from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer, tasks
from src.analyzer.tasks import all_parts
from src.analyzer.types import SemanticType
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("type-rules.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str = "TypeMismatchError") -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any(text in str(item) for item in error.value.exceptions)


def test_ordered_comparison_requires_compatible_numeric_operands() -> None:
    rejects("let value = 1 < 'text'", "Cannot compare")


def test_bitwise_and_shift_require_integer_operands() -> None:
    rejects("let value = 1.0 << 2.0", "requires integer")
    rejects("let value = 1i & 2i", "requires integer")


def test_complex_rejects_ordering_and_floor_division() -> None:
    rejects("let value = 1i < 2i", "Cannot compare")
    rejects("let value = 1i // 2i", "does not support")


@pytest.mark.parametrize(
    "source",
    (
        "let values: list[complex] = []",
        "let values = [complex(1.0, 2.0)]",
        "let values: array[complex, 1] = ![complex(1.0, 2.0)]",
        "let values: set[Option[complex]] = {}",
        "let values: map[int32, complex] = {}",
        "let values: list[Value] = []\nrecord Value:\n    item: complex",
        "let values = {1: complex(1.0, 2.0)}",
    ),
)
def test_complex_collections_are_rejected_during_analysis(source: str) -> None:
    rejects(source, "Complex values are not supported as collection elements")


def test_generic_collection_return_is_rejected_when_specialized_to_complex() -> None:
    rejects(
        """fn collect[T](value: T) -> list[T]:
    return [value]

fn main() -> None:
    let values = collect(complex(1.0, 2.0))
""",
        "Complex values are not supported as collection elements",
    )


def test_generic_local_collection_is_rejected_when_specialized_to_complex() -> None:
    rejects(
        """fn main() -> None:
    print(count(complex(1.0, 2.0)))

fn count[T](value: T) -> int64:
    let values: list[T] = [value]
    return len(values)
""",
        "Complex values are not supported as collection elements",
    )


def test_nested_local_collection_uses_outer_generic_binding() -> None:
    rejects(
        """fn main() -> None:
    print(outer(complex(1.0, 2.0)))

fn outer[T](value: T) -> int64:
    fn inner() -> int64:
        let values: list[T] = [value]
        return len(values)
    return inner()
""",
        "Complex values are not supported as collection elements",
    )


def test_nested_generic_shadowing_does_not_use_outer_complex_binding() -> None:
    analyze(
        """fn main() -> None:
    print(outer(complex(1.0, 2.0)))

fn outer[T](value: T) -> int64:
    fn inner[T](value: T) -> int64:
        let values: list[T] = [value]
        return len(values)
    return inner[int32](1)
"""
    )


def test_nested_generic_specialization_inherits_outer_complex_binding() -> None:
    rejects(
        """fn main() -> None:
    print(outer(complex(1.0, 2.0)))

fn outer[T](value: T) -> int64:
    fn inner[U](item: U) -> int64:
        let values: list[U] = [item]
        return len(values)
    return inner[T](value)
""",
        "Complex values are not supported as collection elements",
    )


@pytest.mark.parametrize(
    "statement",
    ["print(value)", "print(...(value,))", "print(...(), ...(value,))", "value |> print"],
)
def test_specialized_generic_print_rejects_unsupported_type(statement: str) -> None:
    rejects(
        f"""fn show[T](value: T) -> None:
    {statement}

fn main() -> None:
    let value = iter([5])
    show[Iterator[int32]](value)
""",
        "print does not support argument type 'Iterator[int32]'",
    )


def test_specialized_generic_function_value_rejects_unprintable_argument() -> None:
    rejects(
        """fn show[T](value: T) -> None:
    print(value)

fn main() -> None:
    let values = iter([1])
    let display = show[Iterator[int32]]
    display(values)
""",
        "print does not support argument type 'Iterator[int32]'",
    )


def test_generic_print_specialization_rejects_unsupported_junction_members() -> None:
    rejects(
        """fn show[T](value: T) -> None:
    print(value)

fn main() -> None:
    let value: Option[int32] = 5
    show[any[Option[int32]]](any(value))
""",
        "print does not support junction member type in 'any[Option[int32]]'",
    )


@pytest.mark.parametrize(
    ("definition", "call"),
    [
        (
            """class Display[T]:
    fn new(value: T):
        print(value)
""",
            "Display[Iterator[int32]](value)",
        ),
        (
            """class Display:
    pub fn show[T](self, value: T) -> None:
        print(...(value,))
""",
            "Display().show[Iterator[int32]](value)",
        ),
        (
            """class Display[T]:
    pub fn show[U](self, first: T, second: U) -> None:
        print((first, second))
""",
            "Display[Iterator[int32]]().show[int32](value, 5)",
        ),
        (
            """class Display:
    pub fn show[T](self, value: T) -> None:
        print(value)

fn relay[T](value: T) -> None:
    Display().show[T](value)
""",
            "relay[Iterator[int32]](value)",
        ),
    ],
    ids=["class", "method", "generic-class-method", "nested-method"],
)
def test_specialized_generic_method_print_rejects_unsupported_type(definition: str, call: str) -> None:
    rejects(
        f"""{definition}
fn main() -> None:
    let value = iter([5])
    {call}
""",
        "print does not support argument type",
    )


def test_print_specialization_uses_receiver_type_without_class_construction() -> None:
    rejects(
        """class Display[T]:
    fn show(self, value: T) -> None:
        print(value)
    pub fn relay(self, value: T) -> None:
        self.show(value)

fn relay(receiver: Display[Iterator[int32]], value: Iterator[int32]) -> None:
    receiver.relay(value)
""",
        "print does not support argument type 'Iterator[int32]'",
    )


def test_concrete_class_annotation_specializes_print_without_method_call() -> None:
    rejects(
        """class Display[T]:
    pub fn show(self, value: T) -> None:
        print(value)

fn relay(receiver: Display[Iterator[int32]]) -> None:
    return None
""",
        "print does not support argument type 'Iterator[int32]'",
    )


def test_generic_print_defers_check_and_preserves_supported_types_and_shadowing() -> None:
    analyze(
        """fn unused[T](value: T) -> None:
    print(value)

fn show[T](value: T) -> None:
    print(...(value,))

fn shadowed[T](value: T) -> None:
    fn print(argument: T) -> None:
        return None
    print(value)

fn main() -> None:
    let value: Option[int32] = 5
    shadowed[Option[int32]](value)
    show[byte](b'A')
    show[char](c'é')
    show[any[int32, int32]](any(1, 2))
"""
    )


def test_generic_recursive_specialization_that_grows_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """fn grow[T](value: T) -> int32:
    return grow[list[T]]([value])

fn main() -> None:
    print(grow[int32](1))
"""
        )

    assert any("recursively expands type arguments" in str(item) for item in error.value.exceptions)


def test_stable_generic_recursion_does_not_trigger_expansion_error() -> None:
    result = analyze(
        """fn identity[T](value: T) -> T:
    return identity[T](value)

fn main() -> None:
    let value: int32 = identity[int32](1)
"""
    )

    assert str(result["node_types"][id(result["body"][1].children[0].children[0])]) == "int32"


def test_generic_class_collection_is_rejected_when_specialized_to_complex() -> None:
    rejects(
        """class Box[T]:
    values: list[T] = []

    fn new(value: T):
        self.values = [value]

fn main() -> None:
    let box: Box[complex] = Box[complex](complex(1.0, 2.0))
""",
        "Complex values are not supported as collection elements",
    )


def test_generic_class_collection_validation_is_independent_of_declaration_order() -> None:
    rejects(
        """fn main() -> None:
    let box: Box[complex] = Box[complex]()

class Box[T]:
    values: list[T] = []
""",
        "Complex values are not supported as collection elements",
    )


def test_integer_division_returns_float() -> None:
    result = analyze("let value = 1 / 2")

    assert str(result["node_types"][id(result["body"][0].children[0])]) == "float32"


def test_byte_arithmetic_promotes_to_int32() -> None:
    result = analyze("let value = b'A' + 1")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


@pytest.mark.parametrize("source", ["b'A' + b'B'", "b'A' + int8(1)", "b'A' // b'B'", "b'A' % b'B'"])
def test_byte_integer_operations_promote_to_int32(source: str) -> None:
    result = analyze(f"let value = {source}")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


def test_byte_ordering_is_supported() -> None:
    result = analyze("let value = b'\\xff' > b'\\x01'")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "bool"


def test_complex_component_cannot_be_complex() -> None:
    rejects("let value = complex(1i)", "complex as a complex component")


@pytest.mark.parametrize("source", ["'x'", "true", "None", "[1]"])
def test_complex_rejects_non_numeric_components(source: str) -> None:
    rejects(f"let value = complex({source})", "Cannot cast")


@pytest.mark.parametrize("source", ["b'A'", "int8(1)", "int32(1)", "int64(1)", "float32(1.0)", "float64(1.0)"])
def test_complex_accepts_all_numeric_component_types(source: str) -> None:
    result = analyze(f"let value = complex({source}, {source})")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "complex"


@pytest.mark.parametrize("source", ["b'A' & b'B'", "b'A' | b'B'", "b'A' ^ b'B'", "b'A' << 1", "b'A' >> 1"])
def test_byte_bitwise_and_shift_operations_promote_to_int32(source: str) -> None:
    result = analyze(f"let value = {source}")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


def test_byte_power_promotes_to_int32() -> None:
    result = analyze("let value = b'A' ** 2")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


def test_complex_power_without_lowering_is_rejected() -> None:
    rejects("let value = complex(1) ** complex(2)", "Cannot perform operation")


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
@pytest.mark.parametrize(
    ("source", "expected"), [("int32", "int32"), ("int", "int32"), ("int64", "int64"), ("byte", "byte")]
)
def test_char_casts_to_its_code_point(source: str, expected: str) -> None:
    result = analyze(f"let value = {source}(c'é')")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == expected


@pytest.mark.parametrize("source", ["int8(c'a')", "float32(c'a')", "float64(c'a')", "bool(c'a')", "char(97)"])
def test_char_rejects_other_numeric_casts(source: str) -> None:
    rejects(f"let value = {source}", "Cannot cast")


def test_explicit_numeric_cast_is_preserved() -> None:
    result = analyze("let value: float32 = float32(1)")
    expression = result["body"][0].children[0]

    assert expression.type.value == "CastExpression"


def test_unknown_generic_type_is_rejected() -> None:
    rejects("let values: list[Missing] = []", "Unknown type")


def test_empty_inferred_collection_is_rejected_before_codegen() -> None:
    rejects("let values = []", "Cannot infer the type of 'values'")


def test_compound_assignment_validates_operator_domain() -> None:
    rejects(
        """
        fn main() -> None:
            let value: bool = true
            value += false
        """,
        "Cannot perform",
    )


def test_postfix_increment_requires_mutable_numeric_lvalue() -> None:
    rejects("let value = 1++", "assignable")


def test_unary_numeric_and_boolean_operands_are_supported() -> None:
    result = analyze(
        """
        let negative = -1
        let inverted = ~int32(1)
        let negated = not false
        """
    )

    assert str(result["node_types"][id(result["body"][0].children[0])]) == "int32"
    assert str(result["node_types"][id(result["body"][1].children[0])]) == "int32"
    assert str(result["node_types"][id(result["body"][2].children[0])]) == "bool"


def test_unary_byte_complement_remains_rejected() -> None:
    rejects("let value = ~b'A'", "requires integer")


def test_unary_byte_negation_remains_rejected() -> None:
    rejects("let value = -b'A'", "requires signed numeric")


def test_postfix_rejects_immutable_class_field() -> None:
    rejects(
        """
        class Box:
            const value: int32 = 0

        fn main() -> None:
            let box: Box = Box()
            let old = box.value++
        """,
        "requires mutable target",
    )


def test_postfix_rejects_immutable_protocol_field() -> None:
    rejects(
        """
        protocol Counter:
            value: int32

        class Box:
            value: int32 = 0

        fn main() -> None:
            const counter: Counter = Box()
            let old = counter.value++
        """,
        "requires mutable target",
    )


def test_postfix_rejects_record_field() -> None:
    rejects(
        """
        record Counter:
            value: int32

        fn main() -> None:
            let counter: Counter = Counter(1)
            let old = counter.value++
        """,
        "requires mutable target",
    )


def test_ternary_requires_boolean_condition() -> None:
    rejects("let value = 1 ? 2 : 3", "Ternary condition requires bool")


# Coverage: docs/examples/01-basics/09-chained-comparisons.sl
def test_chained_comparison_checks_each_adjacent_operand_pair() -> None:
    rejects(
        "let value = 0 < 1 < 'text'",
        "Cannot compare int32 with string",
    )


def test_ternary_supports_same_type_and_numeric_promotion() -> None:
    result = analyze(
        """
        let same = true ? 1 : 2
        let promoted = true ? int32(1) : int64(2)
        """
    )

    assert str(result["node_types"][id(result["body"][0].children[0])]) == "int32"
    assert str(result["node_types"][id(result["body"][1].children[0])]) == "int64"


def test_union_compares_with_member_and_narrower_union_values() -> None:
    analyze(
        """
        let u: Union[int32, string] = 3
        let wide: Union[bool, int32, string] = true
        let a = u == 3
        let b = 'x' != u
        let c = wide == u
        let d = u != wide
        """
    )


def test_union_comparison_rejects_values_outside_the_union() -> None:
    rejects(
        """
        let u: Union[int32, string] = 3
        let a = u == 1.5
        """,
        "Cannot compare",
    )
    rejects(
        """
        let u: Union[int32, string] = 3
        let wide: Union[bool, int32] = true
        let a = u == wide
        """,
        "Cannot compare",
    )


TYPE_OPERANDS = """
record Point:
    x: int32
class Counter:
    count: int32
    fn new(count: int32):
        self.count = count
fn main() -> None:
    let c = Counter(1)
    let p = Point {{ x: 1 }}
    let u: Union[int32, Point] = p
    let result = {comparison}
"""


@pytest.mark.parametrize(
    ("comparison", "text"),
    (
        ("c is Counter", "requires a union, Option or protocol subject"),
        ("p is Point", "requires a union, Option or protocol subject"),
        ("Counter is not c", "'Counter' names a type, not a value"),
    ),
)
def test_identity_with_a_type_operand_is_a_type_test(comparison: str, text: str) -> None:
    rejects(TYPE_OPERANDS.format(comparison=comparison), text)


@pytest.mark.parametrize("value", ["Counter", "[Point]", "read(Counter)", "Counter == Counter", "c.count + Point"])
def test_a_type_name_is_not_a_value(value: str) -> None:
    rejects(
        "fn read(value: Counter) -> int32:\n    return value.count\n" + TYPE_OPERANDS.format(comparison=value),
        "names a type, not a value",
    )


def test_identity_with_a_member_type_tests_the_union() -> None:
    analyze(TYPE_OPERANDS.format(comparison="u is Point"))


def test_ternary_rejects_none_result() -> None:
    rejects("let value = true ? None : None", "Ternary result cannot be none")


def test_ternary_forms_the_union_of_its_branches() -> None:
    analyze("let value: Union[int32, string] = true ? 1 : 'text'")
    analyze("let value: Union[int32, string] = true ? 1 : 'text'\nlet same = true ? value : 'text'")
    rejects("let value: int32 = true ? 1 : 'text'", "Cannot assign Union[int32, string] to int32")


def test_ternary_accepts_same_option_type() -> None:
    analyze(
        """
        let first: Option[int32] = 1
        let second: Option[int32] = None
        let value = true ? first : second
        """
    )


def test_result_constructor_requires_one_argument() -> None:
    rejects("let value = Ok()", "expects")


def test_a_specialization_that_doubles_is_rejected_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    source = """class Pair[A, B]:
    pub a: A
    pub b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
    fn dup(self) -> int32:
        let p = Pair[Pair[A, B], Pair[A, B]](self, self)
        return 1
fn main() -> None:
    print(Pair[int32, string](1, 'a').dup())
"""
    parts = 0

    def counted(kind: SemanticType) -> Iterator[SemanticType]:
        nonlocal parts
        for part in all_parts(kind):
            parts += 1
            assert parts < 1_000_000, "The bindings went into the type twice"
            yield part

    monkeypatch.setattr(tasks, "all_parts", counted)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("recursively expands type arguments" in str(item) for item in error.value.exceptions)


def test_a_recursive_generic_function_can_give_its_value_to_a_protocol() -> None:
    source = """protocol Named:
    name: string
record User:
    name: string
fn show(value: Named) -> int32:
    return int32(len(value.name))
fn count[T: Named](value: T, depth: int32) -> int32:
    return depth == 0 ? 0 : count(value, depth - 1) + show(value)
fn main() -> None:
    print(count(User { name: 'Ana' }, 2))
"""

    def stop(*_: object) -> None:
        raise TimeoutError("The check of the call does not end")

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(10)
    try:
        analyze(source)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
