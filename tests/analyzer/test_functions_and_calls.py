from textwrap import dedent, indent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.types import INT32, STRING
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("functions.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_forward_function_call_is_resolved() -> None:
    result = analyze(
        """
        fn main() -> None:
            let value: int32 = add(1, 2)

        fn add(left: int32, right: int32) -> int32:
            return left + right
        """
    )

    assert result["body"]


@pytest.mark.parametrize(
    "body",
    [
        "break\nreturn 1",
        "if flag:\n    break\nreturn 1",
        "if flag:\n    return 1\nelse:\n    break\nreturn 2",
        "try:\n    break\nfinally:\n    print(1)\nreturn 1",
    ],
    ids=["direct", "branch", "else", "try"],
)
def test_nonvoid_function_requires_return_after_reachable_loop_break(body: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"fn choose(flag: bool) -> int32:\n    loop:\n{indent(body, '        ')}")

    assert any("Function 'choose' must return int32 on all paths" in str(item) for item in error.value.exceptions)


def test_unknown_function_call_is_semantic_error() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value = missing(1)
            """
        )

    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_local_function_captures_lexical_value() -> None:
    result = analyze(
        """
        fn main() -> None:
            let base: int32 = 10
            fn add(value: int32) -> int32:
                return value + base
            let result: int32 = add(2)
        """
    )

    assert result["diagnostics"] == []


def test_local_function_can_call_itself() -> None:
    result = analyze(
        """
        fn main() -> None:
            fn countdown(n: int32) -> int32:
                if n == 0:
                    return 0
                return countdown(n - 1)
            let result: int32 = countdown(3)
        """
    )

    assert result["diagnostics"] == []


def test_local_generic_function_is_specialized() -> None:
    result = analyze(
        """
        fn main() -> None:
            fn identity[T](value: T) -> T:
                return value
            let number: int32 = identity(4)
            let text: string = identity[string]('ok')
        """
    )

    assert result["diagnostics"] == []


def test_local_generic_function_accepts_explicit_type_argument() -> None:
    result = analyze(
        """
        fn main() -> None:
            fn identity[T](value: T) -> T:
                return value
            let text: string = identity[string]('ok')
        """
    )

    assert result["diagnostics"] == []


def test_local_function_is_not_visible_before_declaration() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let result: int32 = add(2)
                fn add(value: int32) -> int32:
                    return value + 1
            """
        )

    assert any("unknown callable 'add'" in str(item).lower() for item in error.value.exceptions)


def test_nested_main_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                fn main() -> None:
                    return
            """
        )

    assert any("nested main" in str(item).lower() for item in error.value.exceptions)


def test_function_argument_type_mismatch_is_reported() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value: int32 = add('one', 2)

            fn add(left: int32, right: int32) -> int32:
                return left + right
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_non_none_function_requires_return_on_all_paths() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn missing() -> int32:
                let value: int32 = 1
            """
        )

    assert any("must return" in str(item) for item in error.value.exceptions)


def test_generic_collection_parameter_is_type_checked() -> None:
    result = analyze(
        """
        fn first(values: list[int32]) -> int32:
            return values.get(0)

        fn main() -> None:
            let value: int32 = first([1, 2])
        """
    )

    assert result["diagnostics"] == []


def test_generic_identity_call_infers_argument_type_and_specializes_result() -> None:
    result = analyze(
        """
        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            let value: int32 = identity(42)
        """
    )

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (INT32,)
    assert call.metadata["specialized_signature"].parameters == (INT32,)
    assert result["node_types"][id(call)] == INT32


def test_generic_identity_call_accepts_explicit_type_application() -> None:
    result = analyze(
        """
        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            let value: string = identity[string]('x')
        """
    )

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (STRING,)
    assert result["node_types"][id(call)] == STRING


def test_generic_call_rejects_conflicting_repeated_parameter_inference() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn pair[T](left: T, right: T) -> T:
                return left

            fn main() -> None:
                let value: int32 = pair(1, 'x')
            """
        )

    assert any("conflicting inference" in str(item).lower() for item in error.value.exceptions)


def test_generic_call_rejects_conflicting_nested_map_inference() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn choose[T](values: map[string, T], fallback: T) -> T:
                return fallback

            fn main() -> None:
                let value: int32 = choose({'x': 1}, 'x')
            """
        )

    assert any("conflicting inference" in str(item).lower() for item in error.value.exceptions)


def test_generic_call_rejects_wrong_explicit_type_argument_arity() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn identity[T](value: T) -> T:
                return value

            fn main() -> None:
                let value: int32 = identity[int32, string](1)
            """
        )

    assert any("expects 1 type argument(s), got 2" in str(item) for item in error.value.exceptions)


def test_generic_call_checks_arguments_against_explicit_specialization() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn identity[T](value: T) -> T:
                return value

            fn main() -> None:
                let value: string = identity[string](1)
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_generic_call_infers_type_from_expected_return_context() -> None:
    result = analyze(
        """
        fn make[T]() -> Option[T]:
            return None

        fn use() -> Option[string]:
            return make()
        """
    )

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (STRING,)
    assert str(result["node_types"][id(call)]) == "Option[string]"


def test_generic_call_infers_from_another_call_parameter_context() -> None:
    result = analyze(
        """
        fn make[T]() -> Option[T]:
            return None

        fn consume(value: Option[string]) -> None:
            return

        fn main() -> None:
            consume(make())
        """
    )

    nested_call = result["body"][2].children[0].children[0]
    assert nested_call.metadata["resolved_type_arguments"] == (STRING,)


def test_generic_call_rejects_unresolved_type_parameter() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn make[T]() -> T:
                return None

            fn main() -> None:
                let value = make()
            """
        )

    assert any("could not infer type parameter 't'" in str(item).lower() for item in error.value.exceptions)


def test_generic_call_infers_named_arguments_by_parameter_name() -> None:
    result = analyze(
        """
        fn choose[T, U](first: T, second: U) -> T:
            return first

        fn main() -> None:
            let value: int32 = choose(second='x', first=1)
        """
    )

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (INT32, STRING)
