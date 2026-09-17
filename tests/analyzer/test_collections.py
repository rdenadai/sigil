from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import TypeMismatchError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("collections.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_homogeneous_list_literal_is_typed() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: list[int32] = [1, 2, 3]
        """
    )

    declaration = result["body"][0].children[0]
    assert str(result["node_types"][id(declaration)]) == "list[int32]"


def test_mixed_list_literal_infers_union() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values = [1, 'two']
        """
    )

    declaration = result["body"][0].children[0]
    assert str(result["node_types"][id(declaration)]) == "list[Union[int32, string]]"


def test_range_rejects_non_integer_bound() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let values = 0..'end'
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_array_tuple_set_and_map_literals_are_typed() -> None:
    result = analyze(
        """
        fn main() -> None:
            let fixed: array[int32, 2] = ![1, 2]
            let pair: tuple[int32, string] = (1, 'one')
            let tags: set[string] = {'one', 'two'}
            let users: map[int32, string] = {1: 'one'}
        """
    )

    assert len(result["node_types"]) >= 8


def test_primitive_collection_annotations_are_accepted() -> None:
    result = analyze(
        """
        fn main() -> None:
            let integers: list[int64] = [1, 2]
            let precise: list[float64] = [1.0, 2.0]
            let flags: list[bool] = [true, false]
            let values: set[float64] = {1.0, 2.0}
            let pairs: map[bool, bool] = {true: false}
        """
    )

    assert result["diagnostics"] == []


def test_map_get_and_set_validate_key_and_value_types() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: map[string, int32] = {'key': 0}
            let current: int32 = values.get('key', 0)
            values.set('key', current + 1)
        """
    )

    assert result["diagnostics"] == []
