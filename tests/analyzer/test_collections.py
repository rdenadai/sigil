from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import TypeMismatchError
from src.lexer import Lexer
from src.parser import ASTType, Parser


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


@pytest.mark.parametrize(
    ("literal", "expected"),
    (
        ("[1, 'two', true]", "list[Union[bool, int32, string]]"),
        ("[u, 3]", "list[Union[int32, string]]"),
        ("[3, u, w]", "list[Union[bool, int32, string]]"),
        ("{u, w}", "set[Union[bool, int32, string]]"),
        ("{'a': u, 'b': w}", "map[string, Union[bool, int32, string]]"),
        ("{u: 1, w: 2}", "map[Union[bool, int32, string], int32]"),
    ),
)
def test_mixed_union_literal_infers_a_flat_union(literal: str, expected: str) -> None:
    result = analyze(
        f"""
        fn main() -> None:
            let u: Union[int32, string] = 1
            let w: Union[bool, int32] = true
            let values = {literal}
        """
    )

    declaration = result["body"][0].children[2].children[0]
    assert str(result["node_types"][id(declaration)]) == expected


def test_nested_union_annotation_names_the_flat_union() -> None:
    analyze(
        """
        fn main() -> None:
            let nested: Union[int32, Union[string, bool], int32] = 1
            let flat: Union[bool, int32, string] = nested
            let values: list[Union[bool, int32, string]] = [nested, flat, 3]
        """
    )


@pytest.mark.parametrize(
    "statement",
    (
        "let value: Union[int32, None] = None",
        "let values = [1, None]",
        "let values = {'a': None, 'b': 1}",
    ),
)
def test_union_rejects_a_none_member(statement: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                {statement}
            """
        )
    assert any("Union cannot include None" in str(item) for item in error.value.exceptions)


def test_declared_option_elements_accept_none() -> None:
    analyze(
        """
        fn pick(n: int32) -> Option[int32]:
            return match n:
                0 => None
                _ => n
        fn main() -> None:
            let values: list[Option[int32]] = [1, None]
            let named: map[string, Option[int32]] = {'a': None, 'b': 1}
        """
    )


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


def test_variadic_tuple_annotation_accepts_homogeneous_literal() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: tuple[int32, ...] = (1, 2, 3)
        """
    )

    declaration = result["body"][0].children[0]
    assert str(result["node_types"][id(declaration)]) == "tuple[int32, ...]"


def test_variadic_tuple_annotation_rejects_heterogeneous_literal() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let values: tuple[int32, ...] = (1, 'two')
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


@pytest.mark.parametrize("annotation", ["tuple[..., int32]", "tuple[int32, ..., string]"])
def test_tuple_annotation_rejects_invalid_variadic_shape(annotation: str) -> None:
    with pytest.raises(ExceptionGroup):
        analyze(
            f"""
            fn main() -> None:
                let values: {annotation} = (1, 2)
            """
        )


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


@pytest.mark.parametrize("annotation", ["list[int32]", "set[int32]", "map[int32, int32]"])
def test_mutable_collections_are_rejected_as_map_keys(annotation: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                let values: map[{annotation}, int32] = {{}}
            """
        )

    assert any("hashable" in str(item).lower() for item in error.value.exceptions)


def test_record_with_mutable_field_is_rejected_as_map_key() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            record Holder:
                values: list[int32]

            fn main() -> None:
                let values: map[Holder, int32] = {}
            """
        )

    assert any("hashable" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("declarations", "statement", "expected"),
    [
        ("let tables: map[string, map[string, int32]] = {}", "tables.get('a', {})", "map[string, int32]"),
        ("let tags: map[string, set[int32]] = {}", "tags.get('a', {})", "set[int32]"),
        ("", "let values: set[int32] = {}", "set[int32]"),
        ("", "let values: Option[map[string, int32]] = {}", "map[string, int32]"),
        ("", "let values: Option[list[int32]] = []", "list[int32]"),
        ("", "let values: list[list[int32]] = [[]]", "list[int32]"),
        ("", "let values: list[set[int32]] = [{}]", "set[int32]"),
        ("", "let values: map[string, map[string, int32]] = {'a': {}}", "map[string, int32]"),
        ("", "sized({})", "map[string, int32]"),
    ],
)
def test_empty_literal_takes_the_declared_type(declarations: str, statement: str, expected: str) -> None:
    # Coverage program: docs/examples/02-intermediate/08g-map-methods.sl
    result = analyze(
        f"""
        fn sized(values: map[string, int32] = {{}}) -> int64:
            return values.len()

        fn main() -> None:
            {declarations}
            {statement}
        """
    )

    empty = [
        node
        for node in _walk(result["body"][-1])
        if node.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL, ASTType.MAP_LITERAL} and not node.children
    ]
    assert [str(result["node_types"][id(node)]) for node in empty][-1] == expected
    default = result["body"][0].value.params[0].default
    assert str(result["node_types"][id(default)]) == "map[string, int32]"


def _walk(node):
    yield node
    for child in node.children:
        yield from _walk(child)


@pytest.mark.parametrize(
    ("statement", "element"),
    [
        ("let a: set[list[int32]] = {}", "list[int32]"),
        ("let a = {[1]}", "list[int32]"),
        ("let a = {([1], 2)}", "list[int32]"),
        ("let a: set[Option[set[int32]]] = {}", "set[int32]"),
        ("let a = {{'x': 1}}", "map[string, int32]"),
        ("let a: set[Row] = {}", "list[int32]"),
        ("let a = same([1])", "list[int32]"),
        ("let a = Bag[list[int32]]()", "list[int32]"),
    ],
)
def test_a_set_rejects_elements_that_can_change(statement: str, element: str) -> None:
    # docs/examples/02-intermediate/08f-set-methods.sl
    source = f"""
record Row:
    cells: list[int32]

class Bag[T]:
    pub items: set[T] = {{}}

fn same[T](value: T) -> set[T]:
    return {{value}}

fn main() -> None:
    {statement}
"""
    with pytest.raises((ExceptionGroup, TypeMismatchError)) as error:
        analyze(source)
    errors = getattr(error.value, "exceptions", (error.value,))
    assert [item.message for item in errors] == [f"Set element type '{element}' is not hashable"]
    assert analyze(source.replace(statement, "let a = same((1, 'x'))"))["diagnostics"] == []
