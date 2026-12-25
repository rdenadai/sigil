# Coverage: docs/examples/03-advanced/16c-row-types.sl
from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.analyzer.types import ProtocolType
from src.lexer import Lexer
from src.parser import Parser

HEADER = """record Person:
    name: string
    age: int32

class User:
    name: string = 'x'
"""


def analyze(source: str):
    ast = Parser(Lexer("rows.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def errors(source: str) -> list:
    # Signature errors stop predeclaration with one error; body errors arrive as a group.
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        analyze(source)
    return list(getattr(error.value, "exceptions", [error.value]))


def test_rows_with_the_same_fields_in_any_order_are_one_protocol() -> None:
    result = analyze(
        HEADER
        + """fn a(value: { name: string, age: int32, ... }) -> int32:
    return value.age
fn b(value: { age: int32, name: string, ... }) -> int32:
    return a(value)
fn exact(value: { name: string, age: int32 }) -> string:
    return value.name
fn main() -> None:
    print(b(Person { name: 'Ana', age: 3 }))
    print(exact(Person { name: 'Ana', age: 3 }))
"""
    )

    row = result["symbols"]["{age: int32, name: string, ...}"]
    assert row.type == ProtocolType("{age: int32, name: string, ...}")
    assert not row.methods
    assert {name: field.is_mutable for name, field in row.attributes.items()} == {"age": False, "name": False}
    assert "{age: int32, name: string}" in result["symbols"]
    assert set(result["symbols"]["Person"].protocol_implementations) == {
        "{age: int32, name: string, ...}",
        "{age: int32, name: string}",
    }


def test_row_tail_returns_the_callers_record_type() -> None:
    result = analyze(
        HEADER
        + """record Box[T]:
    name: string
    value: T
fn keep[R: row](value: { name: string, ...R }) -> { name: string, ...R }:
    return value
fn main() -> None:
    let person: Person = keep(Person { name: 'Ana', age: 3 })
    let box: Box[int32] = keep(Box[int32] { name: 'b', value: 1 })
    print(person.age + box.value)
"""
    )

    keep = result["symbols"]["keep"]
    assert keep.type_parameter_bounds == ("{name: string, ...}",)
    assert keep.type.returns == "R"


@pytest.mark.parametrize(
    ("source", "code", "text"),
    [
        pytest.param(
            "fn g(p: { name: string, ... }) -> string:\n    return p.name\nfn main() -> None:\n    print(g(User()))\n",
            "E0301",
            "it is a class",
            id="class",
        ),
        pytest.param(
            "fn g(p: { email: string, ... }) -> string:\n    return p.email\nfn main() -> None:\n    print(g(Person { name: 'a', age: 1 }))\n",
            "E0302",
            "has no field 'email'",
            id="missing",
        ),
        pytest.param(
            "fn g(p: { name: int32, ... }) -> int32:\n    return p.name\nfn main() -> None:\n    print(g(Person { name: 'a', age: 1 }))\n",
            "E0303",
            "requires 'int32'",
            id="fieldtype",
        ),
        pytest.param(
            "fn g(p: { name: string }) -> string:\n    return p.name\nfn main() -> None:\n    print(g(Person { name: 'a', age: 1 }))\n",
            "E0310",
            "closed row type",
            id="closed",
        ),
        pytest.param(
            "fn g(p: { name: string, ... }) -> int32:\n    return p.age\n",
            "E0308",
            "Unknown member 'age'",
            id="unknownfield",
        ),
        pytest.param(
            "fn g(p: { name: string, name: string, ... }) -> None:\n    pass\n",
            "E0311",
            "Duplicate row field 'name'",
            id="dup",
        ),
        pytest.param("record Holder:\n    p: { name: string, ... }\n", "E0312", "record fields", id="recordfield"),
        pytest.param(
            "class Holder:\n    p: list[{ name: string, ... }] = []\n", "E0312", "class fields", id="classfield"
        ),
        pytest.param(
            "fn main() -> None:\n    let a: Union[{ name: string, ... }, int32] = Person { name: 'a', age: 1 }\n",
            "E0312",
            "has row type member",
            id="unionmember",
        ),
        pytest.param(
            "fn g(p: { name: string, ... }) -> None:\n    let xs = [p, 3]\n",
            "E0312",
            "has row type member",
            id="inferredunion",
        ),
        pytest.param(
            "fn g(p: { name: string, ... }) -> bool:\n    return p is Person\n",
            "E0313",
            "Type test on row value",
            id="typetest",
        ),
        pytest.param(
            "fn g(p: { name: string, ... }) -> int32:\n    return match p:\n        _: Person => 1\n        _ => 2\n",
            "E0313",
            "Type test on row value",
            id="match",
        ),
        pytest.param(
            "fn g(p: { name: string, ...R }) -> None:\n    pass\n", "E0314", "declares 'R: row'", id="tailundeclared"
        ),
        pytest.param(
            "fn g[R: row](p: { name: string, ... }) -> None:\n    pass\n",
            "E0314",
            "must appear as a row tail",
            id="tailunused",
        ),
        pytest.param(
            "fn g[R: row](p: { name: string, ...R }) -> { age: int32, ...R }:\n    return p\n",
            "E0314",
            "must list the same fields",
            id="taildiff",
        ),
        pytest.param("class Box[R: row]:\n    x: int32 = 0\n", "E0314", "only valid on functions", id="classrow"),
        pytest.param(
            "fn g(p: { name: string, ... }) -> None:\n    p.name := 'b'\n",
            "E0366",
            "Cannot assign to read-only row field 'name'",
            id="write",
        ),
        pytest.param(
            "fn g[R: row](p: { name: string, ...R }) -> None:\n    p.name := 'b'\n",
            "E0366",
            "Cannot assign to read-only row field 'name'",
            id="tailwrite",
        ),
        pytest.param(
            "fn g(p: { tags: list[string], ... }) -> None:\n    p.tags.append('z')\n",
            "E0366",
            "Cannot mutate constant list 'tags'",
            id="listmutation",
        ),
        pytest.param(
            "fn g[R: row](p: { m: map[string, int32], ...R }) -> None:\n    p.m.clear()\n",
            "E0366",
            "Cannot mutate constant map 'm'",
            id="tailmapmutation",
        ),
        pytest.param(
            "fn g(s: Union[Person, int32]) -> None:\n    let r: { name: string, ... } = s\n",
            "E0301",
            "it is a union",
            id="union",
        ),
        pytest.param(
            "record Pet:\n    name: string\n\nfn g(s: Union[Person, Pet]) -> None:\n    let r: Option[{ name: string, ... }] = s\n",
            "E0301",
            "it is a union",
            id="optionunion",
        ),
        pytest.param(
            "fn g(p: { name: string, age: int32, ... }) -> None:\n    let q: { name: string, ... } = p\n",
            "E0301",
            "it is another row",
            id="rowtorow",
        ),
        pytest.param(
            "fn g[T](p: { name: T, ... }) -> None:\n    pass\n", "E0311", "cannot use a type parameter", id="typeparam"
        ),
        pytest.param(
            "fn g(p: { name: string, ... }) -> bool:\n    return p == Person { name: 'a', age: 1 }\n",
            "E0300",
            "Cannot compare",
            id="eqmixed",
        ),
    ],
)
def test_row_rejections_report_their_codes(source: str, code: str, text: str) -> None:
    found = [(item.code, str(item)) for item in errors(HEADER + source)]
    assert any(item_code == code and text in message for item_code, message in found), found


def test_a_variable_that_hides_the_record_of_a_value_is_an_error() -> None:
    source = """fn named(p: { name: string, ... }) -> string:
    return p.name
fn main() -> None:
    let Person = Person { name: 'a', age: 1 }
    print(named(Person))
"""
    assert [(item.code, item.message) for item in errors(HEADER + source)] == [
        ("E0360", "Another 'Person' hides the record 'Person' here")
    ]
