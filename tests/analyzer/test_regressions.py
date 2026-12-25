from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("regression.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def errors(source: str) -> list[str]:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    return [str(item) for item in error.value.exceptions]


def test_if_block_does_not_leak_local_variable() -> None:
    messages = errors(
        """
        fn main() -> None:
            if true:
                let hidden: int32 = 1
            print(hidden)
        """
    )

    assert any("Undefined variable 'hidden'" in message for message in messages)


def test_nested_block_allows_shadowing() -> None:
    analyze(
        """
        fn main() -> None:
            let value: int32 = 1
            if true:
                let value: int32 = 2
                print(value)
        """
    )


def test_uninitialized_class_attribute_is_valid() -> None:
    analyze(
        """
        class Point:
            x: int32
        """
    )


def test_try_requires_result_return_type() -> None:
    messages = errors(
        """
        fn inner() -> Result[int32, string]:
            return Ok(1)

        fn outer() -> int32:
            let value: int32 = try inner()
            return value
        """
    )

    assert any("Result" in message and "try" in message for message in messages)


def test_lambda_body_is_analyzed_and_assignable_to_callable() -> None:
    messages = errors(
        """
        fn main() -> None:
            const transform: Callable[int32, int32] = lambda x: int32 -> int32 => x + missing
        """
    )

    assert any("Undefined variable 'missing'" in message for message in messages)


def test_callable_accepts_function_value() -> None:
    analyze(
        """
        fn identity(value: int32) -> int32:
            return value

        const transform: Callable[int32, int32] = identity
        """
    )


def test_in_checks_collection_membership() -> None:
    analyze(
        """
        fn main() -> None:
            let values: list[int32] = [1, 2]
            if 1 in values:
                print(1)
        """
    )


def test_in_checks_string_membership() -> None:
    analyze(
        """
        fn main() -> None:
            if 'a' in 'abc':
                print(1)
        """
    )


def test_incompatible_equality_is_rejected() -> None:
    messages = errors(
        """
        fn main() -> None:
            let number: int32 = 1
            let text: string = 'one'
            if number == text:
                print(number)
        """
    )

    assert any("compare" in message or "compatible" in message for message in messages)


def test_infinite_loop_with_return_satisfies_return_analysis() -> None:
    analyze(
        """
        fn forever() -> int32:
            loop:
                return 1
        """
    )


def test_division_by_zero_is_rejected() -> None:
    messages = errors("let value: int32 = 1 / 0")

    assert any("zero" in message.lower() for message in messages)


@pytest.mark.parametrize("operator", ["/", "//", "%"])
def test_prefixed_divisor(operator: str) -> None:
    analyze(f"let value = 8 {operator} 0x2")
    assert any("Division by zero" in message for message in errors(f"let value = 8 {operator} 0x0"))


@pytest.mark.parametrize(("lexeme", "value"), [("007", 7), ("0_7", 7), ("-007", -7)])
def test_inferred_integer_with_leading_zero(lexeme: str, value: int) -> None:
    result = analyze(f"let number = {lexeme}")
    assert result["symbols"]["number"].compile_time_integer == value


def test_member_assignment_checks_const_and_type() -> None:
    messages = errors(
        """
        class Point:
            const x: int32 = 1

        fn main() -> None:
            let point: Point = Point()
            point.x = 'wrong'
        """
    )

    assert any("constant" in message or "Cannot assign" in message for message in messages)


def test_inherited_members_are_visible() -> None:
    analyze(
        """
        class Parent:
            x: int32 = 1

        class Child(Parent):
            y: int32 = 2

        fn main() -> None:
            let child: Child = Child()
            print(child.x)
        """
    )


def test_unknown_named_type_is_rejected() -> None:
    messages = errors(
        """
        fn main() -> None:
            let value: MissingType = 1
        """
    )

    assert any("MissingType" in message for message in messages)


def test_union_titlecase_annotation_is_supported() -> None:
    analyze("let value: Union[int32, string] = 'text'")


def test_string_is_iterable() -> None:
    analyze(
        """
        fn main() -> None:
            for character in 'abc':
                print(character)
        """
    )


def test_option_auto_wraps_inner_value() -> None:
    analyze("let value: Option[int32] = 1")


def test_result_does_not_accept_none() -> None:
    messages = errors(
        """
        fn compute() -> Result[int32, string]:
            return None
        """
    )

    assert any("Cannot return" in message for message in messages)


def test_option_can_contain_result_or_none() -> None:
    analyze(
        """
        fn compute() -> Option[Result[int32, string]]:
            return None
        """
    )
