from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.types import ArrayType, INT8
from src.lexer import Lexer
from src.parser import Parser


INVALID_ARRAY_LENGTH = "Array length must be a non-negative compile-time integer"


def parse_source(source: str):
    return Parser(Lexer("static-arrays.sl", dedent(source).splitlines()).tokenize()).parse()


def analyze(source: str):
    return SemanticAnalyzer(parse_source(source)).analyze()


def semantic_diagnostic(error_type: type[SemanticError], message: str) -> pytest.RaisesExc:
    return pytest.RaisesExc(error_type, check=lambda error: type(error) is error_type and error.message == message)


def test_array_length_uses_compile_time_binding_snapshot() -> None:
    result = analyze(
        """
        fn main() -> None:
            let a: int8 = 8
            let N = a
            let values: array[int8, N] = ![0, 1, 2, 3, 4, 5, 6, 7]
            a := 16
        """
    )

    declaration = result["body"][0].children[2]
    array_type = result["node_types"][id(declaration)]
    assert isinstance(array_type, ArrayType)
    assert array_type.element == INT8
    assert array_type.length == 8


def test_runtime_value_cannot_be_array_length() -> None:
    ast = parse_source(
        """
        fn size() -> int32:
            return 8

        fn main() -> None:
            let values: array[int8, size()] = ![]
        """
    )

    with pytest.RaisesGroup(semantic_diagnostic(SemanticError, INVALID_ARRAY_LENGTH)):
        SemanticAnalyzer(ast).analyze()


def test_top_level_compile_time_binding_is_available_in_function_signature() -> None:
    result = analyze(
        """
        let N = 8

        fn take(values: array[int8, N]) -> None:
            return

        fn main() -> None:
            let values: array[int8, 8] = ![0, 1, 2, 3, 4, 5, 6, 7]
            take(values)
        """
    )

    assert result["symbols"]["take"].type.parameters[0].length == 8


def test_array_lengths_are_part_of_type_compatibility() -> None:
    ast = parse_source(
        """
        fn take(values: array[int8, 2]) -> None:
            return

        fn main() -> None:
            let values: array[int8, 3] = ![1, 2, 3]
            take(values)
        """
    )

    with pytest.RaisesGroup(
        semantic_diagnostic(TypeMismatchError, "Argument 1 expects array[int8, 2], got array[int8, 3]")
    ):
        SemanticAnalyzer(ast).analyze()


def test_zero_length_array_is_valid() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: array[int8, 0] = ![]
        """
    )

    assert result["diagnostics"] == []


def test_array_literal_elements_match_declared_type() -> None:
    ast = parse_source(
        """
        fn main() -> None:
            let values: array[int8, 2] = ![true, 2]
        """
    )

    with pytest.RaisesGroup(semantic_diagnostic(TypeMismatchError, "Cannot assign bool to int8")):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("length", ["1 / 2", "1 // 0", "9223372036854775807 + 1"])
def test_array_length_must_be_valid_integer_expression(length: str) -> None:
    ast = parse_source(
        f"""
        fn main() -> None:
            let values: array[int8, {length}] = ![]
        """
    )

    with pytest.RaisesGroup(semantic_diagnostic(SemanticError, INVALID_ARRAY_LENGTH)):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    ("expression", "expected"),
    [("1 + 2", 3), ("5 - 2", 3), ("2 * 3", 6), ("7 // 2", 3), ("7 % 4", 3), ("-(1 - 4)", 3)],
)
def test_supported_array_length_arithmetic(expression: str, expected: int) -> None:
    literal = ", ".join(str(index) for index in range(expected))
    result = analyze(
        f"""
        fn main() -> None:
            let values: array[int8, {expression}] = ![{literal}]
        """
    )

    assert any(isinstance(value, ArrayType) and value.length == expected for value in result["node_types"].values())


def test_static_array_can_be_iterated() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: array[int8, 2] = ![1, 2]
            for value in values:
                let copy: int8 = value
        """
    )

    assert result["diagnostics"] == []


def test_static_array_len_and_get_are_typed() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: array[int8, 2] = ![1, 2]
            let size: int64 = values.len()
            let value: int8 = values.get(1)
        """
    )

    assert result["diagnostics"] == []


def test_string_escape_errors_are_reported_during_analysis() -> None:
    ast = parse_source(
        r"""
        fn main() -> None:
            let value: string = '\q'
        """
    )

    with pytest.RaisesGroup(semantic_diagnostic(SemanticError, "string literal must contain valid UTF-8 text")):
        SemanticAnalyzer(ast).analyze()


def test_static_array_index_iteration_is_typed() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: array[int8, 2] = ![1, 2]
            for index, value in values:
                let copied_index: int32 = index
                let copied_value: int8 = value
        """
    )

    assert result["diagnostics"] == []


def test_static_array_set_requires_mutable_array_and_matching_value() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: array[int8, 2] = ![1, 2]
            let replacement: int8 = 3
            values.set(0, replacement)
        """
    )

    assert result["diagnostics"] == []

    ast = parse_source(
        """
        fn main() -> None:
            const values: array[int8, 2] = ![1, 2]
            let replacement: int8 = 3
            values.set(0, replacement)
        """
    )

    with pytest.RaisesGroup(semantic_diagnostic(SemanticError, "Cannot mutate constant array 'values'")):
        SemanticAnalyzer(ast).analyze()


def test_static_array_contains_returns_bool() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: array[int32, 2] = ![1, 2]
            let present: bool = values.contains(2)
        """
    )

    assert result["diagnostics"] == []


def test_static_array_contains_rejects_nested_arrays() -> None:
    ast = parse_source(
        """
        fn main() -> None:
            let values: array[array[int32, 1], 2] = ![![1], ![2]]
            let present: bool = values.contains(![1])
        """
    )

    with pytest.RaisesGroup(
        semantic_diagnostic(TypeMismatchError, "array.contains does not support element type array[int32, 1]")
    ):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("operator", ["and", "or"])
def test_array_length_is_unknown_after_conditional_assignment(operator: str) -> None:
    source = f"""let flag: bool = false
let size: int32 = 3
let checked = flag {operator} ((size := 5) > 0)

fn consume(values: array[int32, size]) -> int32:
    return 1

fn main() -> None:
    let values: array[int32, 3] = ![1, 2, 3]
    print(consume(values))
"""
    ast = parse_source(source)

    # A second diagnostic would mean the signature used the conditional value.
    with semantic_diagnostic(SemanticError, INVALID_ARRAY_LENGTH):
        SemanticAnalyzer(ast).analyze()
