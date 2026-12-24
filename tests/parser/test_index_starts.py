"""`name[...]` holds an index or type arguments; what an index starts with must not decide alone."""

import pytest

from conftest import find_first
from src.parser import ASTNode, ASTType

STARTS = [
    "0",
    "-1",
    "~i",
    "not i",
    "(i)",
    "2.5",
    "true",
    "'c'",
    "'c'.len() % 2",
    "c'a'",
    "b'a'",
    "`{i}`.len()",
    "![1, 2].len()",
    "[1, 2].len()",
    "{1, 2}.len()",
    "{'a'}.len()",
    "{'a': 1, 'b': 2}.len()",
    "i + 1",
    "i in {1, 2}",
    "g(1) == {1, 2}",
    "g(1, 2)",
    "a.b(1, 2)",
    "int32(i)",
    "string(i).len()",
    "complex(1, 2)",
    "any(1, 2).collapse()",
    "all(1)",
    "P { n: 1, m: 2 }.n",
    "comptime g(1)",
    "lambda x: int32 => x",
    "self.n",
    "g[int32](1)",
]
PLACES = ["v[{}]", "v[{}](1)", "v[{}].m(1)", "b.v[{}]", "b.v[{}](1)", "b.v[{}].m(1)", "g()[{}]", "g().v[{}](1)"]


def _shape(value):
    if isinstance(value, ASTNode):
        metadata = {key: _shape(item) for key, item in value.metadata.items() if key != "junction_receiver_expression"}
        # The parser numbers the receivers of `v[i].m()` by position.
        name = "receiver" if str(value.value).startswith("__junction_receiver") else _shape(value.value)
        receiver = _shape(value.metadata.get("junction_receiver_expression"))
        return value.type, name, _shape(value.children), metadata, receiver
    if isinstance(value, (list, tuple)):
        return [_shape(item) for item in value]
    return value


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("start", STARTS)
def test_an_index_means_the_same_as_its_parenthesized_form(parse, place, start):
    def shape(index):
        return _shape(parse(f"fn main() -> None:\n    let r = {place.format(index)}\n")["body"])

    assert shape(start) == shape(f"({start})")


@pytest.mark.parametrize(
    ("source", "count"),
    [
        ("make[int32](1)", 1),
        ("make[string]", 1),
        ("make[None](1)", 1),
        ("make[list[int32], Item](1)", 2),
        ("make[any[int32, string]](1)", 1),
        ("make[{ x: int32, y: int32 }](1)", 1),
        ("Box[Item](1)", 1),
        ("Box[T=string](1)", 1),
        ("make[T=string](1)", 1),
        ("make[int32, T=string]", 2),
        ("make[T=string]", 1),
        ("Box[T=string].make(1)", 1),
    ],
)
def test_types_in_brackets_are_still_type_arguments(parse, source, count):
    node = find_first(parse(f"fn main() -> None:\n    let r = {source}\n"), ASTType.VARIABLE_DECLARATION).children[0]
    assert len(node.metadata["type_arguments"]) == count
