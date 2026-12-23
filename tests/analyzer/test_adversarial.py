from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("adversarial.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any(text in str(item) for item in error.value.exceptions)


def test_nested_collection_types() -> None:
    analyze("let values: list[list[int32]] = [[1], [2, 3]]")


def test_empty_collection_uses_declared_context() -> None:
    analyze("let values: list[int32] = []")


def test_empty_collection_without_context_is_rejected() -> None:
    rejects("let values = []", "Cannot infer the type of 'values'")


def test_map_key_and_value_types_are_checked() -> None:
    rejects("let values: map[string, int32] = {'x': 'wrong'}", "Cannot assign")


def test_range_requires_integer_bounds() -> None:
    rejects("let values = 1.0..3.0", "Range bounds must be integer")


def test_numeric_boundary_is_inclusive() -> None:
    analyze("let value: int8 = 127")
    rejects("let value: int8 = 128", "out of range")


def test_option_auto_wrap_respects_inner_type() -> None:
    rejects("let value: Option[int32] = 'wrong'", "Cannot assign")


def test_result_try_error_type_is_checked() -> None:
    rejects(
        """
        fn inner() -> Result[int32, string]:
            return Err('failed')

        fn outer() -> Result[int32, int32]:
            let value: int32 = try inner()
            return Ok(value)
        """,
        "incompatible",
    )


def test_match_guard_requires_bool() -> None:
    rejects(
        """
        fn classify(value: int32) -> int32:
            return match value:
                1 if 2 => 10
                _ => 0
        """,
        "guard requires bool",
    )


def test_break_and_continue_require_loop() -> None:
    rejects("fn main() -> None:\n    continue", "continue outside loop")


def test_break_inside_inner_function_cannot_jump_outer_loop() -> None:
    rejects(
        """
        fn main() -> None:
            let x: int32 = 1
            loop x > 0:
                fn inner() -> None:
                    break
                inner()
                x -= 1
        """,
        "break outside loop",
    )


def test_continue_inside_inner_function_cannot_jump_outer_loop() -> None:
    rejects(
        """
        fn main() -> None:
            let x: int32 = 1
            loop x > 0:
                fn inner() -> None:
                    continue
                inner()
                x -= 1
        """,
        "continue outside loop",
    )


def test_inner_function_loop_context_does_not_leak() -> None:
    """A function declared inside a loop has its own loop-context and may use
    break and continue normally without affecting the outer loop."""
    analyze(
        """
        fn main() -> None:
            let x: int32 = 1
            loop x > 0:
                fn inner() -> None:
                    loop x > 0:
                        if x == 1:
                            break
                inner()
                x -= 1
        """
    )


def test_loop_condition_must_be_bool() -> None:
    rejects(
        """
        fn main() -> None:
            loop 1:
                break
        """,
        "Loop condition requires bool",
    )


def test_loop_condition_rejects_string() -> None:
    rejects(
        """
        fn main() -> None:
            loop 'hi':
                break
        """,
        "Loop condition requires bool",
    )


def test_forward_function_reference_is_valid() -> None:
    analyze(
        """
        fn first() -> int32:
            return second()

        fn second() -> int32:
            return 1
        """
    )


def test_recursive_call_is_valid() -> None:
    analyze(
        """
        fn factorial(value: int32) -> int32:
            if value <= 1:
                return 1
            return value * factorial(value - 1)
        """
    )


def test_deep_unknown_condition_reports_one_error() -> None:
    rejects(
        """
        fn main() -> None:
            if missing:
                if also_missing:
                    print(1)
        """,
        "Undefined variable 'missing'",
    )


def test_expression_operator_matrix() -> None:
    analyze(
        """
        fn main() -> None:
            let enabled: bool = true
            let disabled: bool = not enabled
            let selected: int32 = enabled ? 1 : 0
            let combined: bool = enabled and disabled
            let value: int32 = 1
            value := selected
            print(combined)
        """
    )


def test_string_template_interpolation_is_analyzed() -> None:
    analyze(
        """
        fn main() -> None:
            let value: int32 = 1
            print(`value: {value}`)
        """
    )


@pytest.mark.parametrize("receiver", ["self", ""])
def test_interpolation_accepts_to_string_with_explicit_or_implicit_self(receiver: str) -> None:
    analyze(
        f"""
        class Money:
            fn to_string({receiver}) -> string:
                return 'money'

        fn main() -> None:
            let price = Money()
            print(`total: {{price}}`)
        """
    )


@pytest.mark.parametrize("protocol", ["Stringable", "Named"])
def test_protocol_accepts_a_method_with_implicit_self(protocol: str) -> None:
    analyze(
        f"""
        protocol Named:
            fn to_string(self) -> string:
                ...

        class Money:
            fn to_string() -> string:
                return 'money'

        fn show(value: {protocol}) -> string:
            return value.to_string()

        fn main() -> None:
            print(show(Money()))
        """
    )


def test_a_stringable_value_calls_to_string() -> None:
    analyze(
        """
        class Money:
            fn to_string(self) -> string:
                return 'money'

        fn show(value: Stringable) -> string:
            return value.to_string()
        """
    )


def test_interpolation_finds_an_inherited_to_string() -> None:
    analyze(
        """
        class Base:
            fn to_string() -> string:
                return 'base'

        class Child(Base):
            fn new():
                return self

        fn main() -> None:
            let child = Child()
            print(`{child}`)
        """
    )


@pytest.mark.parametrize("value", ["Box[int32](1)", "Box[Box[int32]](Box[int32](1))", "Named[int32](1)"])
def test_interpolation_accepts_a_specialized_class(value: str) -> None:
    analyze(
        f"""
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn to_string(self) -> string:
                return 'box'

        class Named[T](Box[T]):
            fn new(value: T):
                super(value)

        fn main() -> None:
            let box = {value}
            print(`{{box}}`)
        """
    )


def test_interpolation_rejects_a_specialized_class_without_to_string() -> None:
    rejects(
        """
        class Empty[T]:
            fn get(self) -> int32:
                return 1

        fn main() -> None:
            let empty = Empty[int32]()
            print(`{empty}`)
        """,
        "class 'Empty' must implement Stringable.to_string()",
    )


def test_interpolation_rejects_static_to_string() -> None:
    rejects(
        """
        class Money:
            static fn to_string() -> string:
                return 'money'

        fn main() -> None:
            let price = Money()
            print(`total: {price}`)
        """,
        "must implement Stringable.to_string()",
    )


def test_class_method_call_is_type_checked() -> None:
    analyze(
        """
        class Counter:
            fn current(self) -> int32:
                return 1

        fn main() -> None:
            let counter: Counter = Counter()
            let value: int32 = counter.current()
        """
    )
