"""Iterator analyzer coverage for docs/examples/04-expert/26-iterators.sl."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import TypeMismatchError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("iterators.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_iter_tuple_returns_iterator_of_element_type() -> None:
    result = analyze(
        """
        fn first() -> Iterator[int32]:
            let values: tuple[int32, ...] = (1, 2, 3)
            let cursor = iter(values)
            return cursor
        """
    )

    declaration = result["body"][0].children[1]
    assert str(result["node_types"][id(declaration)]) == "Iterator[int32]"


def test_next_accepts_only_iterator_values() -> None:
    result = analyze(
        """
        fn first() -> Result[Option[int32], PipelineError]:
            let values: tuple[int32, ...] = (1, 2, 3)
            let cursor = iter(values)
            return next(cursor)
        """
    )

    assert result["body"]


def test_iter_rejects_heterogeneous_tuple() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn first() -> Iterator[int32]:
                return iter((1, 'two'))
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_next_rejects_concrete_tuple_source() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn first() -> Result[Option[int32], PipelineError]:
                return next((1, 2, 3))
            """
        )

    assert "next expects Iterator" in str(error.value)


def test_iter_accepts_list() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: list[int32] = [1, 2]
            let cursor: Iterator[int32] = iter(values)
        """
    )

    assert result["body"]


def test_iter_accepts_set() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: set[int32] = {1, 2}
            let cursor: Iterator[int32] = iter(values)
        """
    )

    assert result["body"]


def test_iter_accepts_range() -> None:
    result = analyze(
        """
        fn main() -> None:
            let cursor: Iterator[int32] = iter(range(1, 4))
        """
    )

    assert result["body"]


def test_iter_accepts_string_as_char_iterator() -> None:
    result = analyze(
        """
        fn main() -> None:
            let cursor: Iterator[char] = iter('aé')
        """
    )

    assert result["body"]


def test_iter_accepts_map_as_entry_iterator() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: map[int32, string] = {1: 'one', 2: 'two'}
            let cursor: Iterator[Entry[int32, string]] = iter(values)
        """
    )

    assert result["body"]


def test_a_loop_over_a_map_names_iter() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("fn main() -> None:\n    for item in {1: 'one'}:\n        print(1)\n")
    assert error.value.exceptions[0].help == "Use `iter(...)`: each entry has a `key` and a `value`"


def test_take_and_skip_accept_iterators() -> None:
    result = analyze(
        """
        fn main() -> None:
            let cursor: Iterator[int32] = iter(range(1, 5))
            let first: Iterator[int32] = take(cursor, 2)
            let rest: Iterator[int32] = skip(cursor, 1)
        """
    )

    assert result["body"]


def test_transform_and_filter_infer_iterator_types() -> None:
    result = analyze(
        """
        fn double(value: int32) -> int32:
            return value * 2

        fn positive(value: int32) -> bool:
            return value > 0

        fn main() -> None:
            let values: Iterator[int32] = iter(range(1, 5))
            let doubled: Iterator[int32] = transform(values, double)
            let filtered: Iterator[int32] = filter(doubled, positive)
        """
    )

    assert result["body"]


def test_transform_rejects_callback_with_wrong_input_type() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn double(value: int64) -> int32:
                return 1

            fn main() -> None:
                let values: Iterator[int32] = iter(range(1, 3))
                let doubled: Iterator[int32] = transform(values, double)
            """
        )

    assert "transform callback parameter does not match element type" in str(error.value)


def test_filter_rejects_callback_with_wrong_input_type() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn positive(value: int64) -> bool:
                return true

            fn main() -> None:
                let values: Iterator[int32] = iter(range(1, 3))
                let filtered: Iterator[int32] = filter(values, positive)
            """
        )

    assert "filter callback parameter does not match element type" in str(error.value)


def test_transform_rejects_none_callback_result() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn observe(value: int32) -> None:
                return None

            fn main() -> None:
                let values: Iterator[None] = transform(range(1, 3), observe)
            """
        )

    assert "transform callback must return a value" in str(error.value)


def test_iterator_is_not_hashable() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let cursor: Iterator[int32] = iter(range(1, 2))
                let values: map[Iterator[int32], int32] = {cursor: 1}
            """
        )

    assert "Map key type 'Iterator[int32]' is not hashable" in str(error.value)


def test_adapters_accept_concrete_sources() -> None:
    result = analyze(
        """
        fn double(value: int32) -> int32:
            return value * 2

        fn main() -> None:
            let first: Iterator[int32] = take([1, 2, 3], 2)
            let doubled: Iterator[int32] = transform([1, 2, 3], double)
        """
    )

    assert result["body"]


def test_to_list_returns_result_list() -> None:
    result = analyze(
        """
        fn main() -> Result[None, PipelineError]:
            let values: Result[list[int32], PipelineError] = to_list(range(1, 4))
            return Ok(None)
        """
    )

    assert result["body"]


def test_reduce_returns_result_accumulator() -> None:
    result = analyze(
        """
        fn add(total: int32, value: int32) -> int32:
            return total + value

        fn main() -> Result[None, PipelineError]:
            let total: Result[int32, PipelineError] = reduce(range(1, 4), 0, add)
            return Ok(None)
        """
    )

    assert result["body"]


def test_each_requires_none_callback_and_returns_result_none() -> None:
    result = analyze(
        """
        fn observe(value: int32) -> None:
            print(value)

        fn main() -> Result[None, PipelineError]:
            let done: Result[None, PipelineError] = each(range(1, 3), observe)
            return Ok(None)
        """
    )

    assert result["body"]


def test_generic_function_infers_iterator_element_type() -> None:
    result = analyze(
        """
        fn identity[T](cursor: Iterator[T]) -> Iterator[T]:
            return cursor

        fn main() -> None:
            let values: list[int32] = [1, 2]
            let cursor: Iterator[int32] = identity(iter(values))
        """
    )

    assert result["body"]


def test_iterator_loop_requires_result_return_type() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let values: list[int32] = [1]
                for value in iter(values):
                    print(value)
            """
        )

    assert "Iterator loops require" in str(error.value)


def test_range_rejects_zero_step() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let cursor: Iterator[int32] = iter(range(1, 4, 0))
            """
        )

    assert any("range step cannot be zero" in str(item) for item in error.value.exceptions)
