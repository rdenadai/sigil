"""Rejected calls to builtin methods, for the examples that docs/examples/README.md lists as methods."""

from textwrap import indent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

PRELUDE = """record Entry:
    count: int32

record Packed:
    items: list[int32]

class Holder:
    pub open: list[int32]
    pub const fixed: list[int32] = [1]

    pub fn new(open: list[int32]) -> Holder:
        self.open = open

fn any_order[T](values: list[T]) -> None:
    PLACEHOLDER

fn main() -> None:
    let numbers: list[int32] = [1, 2]
    let wide: list[float64] = [1.0]
    let flags: list[bool] = [true]
    let entries: list[Entry] = [Entry { count: 1 }]
    let nested: list[list[int32]] = [[1]]
    let either = any(numbers, [3])
    let unique: set[int64] = {1}
    let either_set = any(unique, unique)
    let counts: map[string, int32] = {'a': 1}
    let either_map = any(counts, counts)
    let name: string = 'a'
"""


def analyze(body: str, generic: str = "values.len()") -> None:
    source = PRELUDE.replace("PLACEHOLDER", generic) + indent(body, "    ")
    SemanticAnalyzer(Parser(Lexer("methods.sl", source.splitlines()).tokenize()).parse()).analyze()


def errors(body: str, generic: str = "values.len()") -> str:
    with pytest.raises(ExceptionGroup) as raised:
        analyze(body, generic)
    return "\n".join(str(error) for error in raised.value.exceptions)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("numbers.set(0, 'a')", "string"),
        ("numbers.set(0)", "expects 2 arguments, got 1"),
        ("numbers.insert('a', 1)", "string"),
        ("numbers.insert(0, 1.5)", "float"),
        ("numbers.remove()", "expects 1 arguments, got 0"),
        ("numbers.remove(1.5)", "float"),
        ("numbers.contains('a')", "string"),
        ("numbers.pop(1)", "list.pop expects no arguments"),
        ("numbers.sort(1)", "list.sort expects a function with one parameter as 'by'"),
        ("let x: int32 = numbers.pop()", "Option"),
        ("let x: int32 = numbers.contains(1)", "bool"),
        ("flags.sort()", "list.sort does not support element type bool"),
        ("entries.sort()", "list.sort does not support element type Entry"),
        ("nested.sort()", "list.sort does not support element type list"),
        ("nested.contains(1)", "Argument 1 expects list[int32], got int32"),
        ("numbers.missing()", "Unknown collection member 'missing'"),
    ],
)
def test_invalid_list_calls_are_rejected(body: str, message: str) -> None:
    assert message in errors(body)


@pytest.mark.parametrize(
    "body", ["entries.contains(Entry { count: 1 })", "any_order(entries)", "nested.contains([1])", "any_order(nested)"]
)
def test_list_contains_accepts_every_element_with_equality(body: str) -> None:
    # Coverage program: docs/examples/02-intermediate/08e-list-methods.sl
    analyze(body, generic="values.contains(values.get(0))")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("unique.add('a')", "string"),
        ("unique.add()", "expects 1 arguments, got 0"),
        ("unique.remove(1.5)", "float"),
        ("unique.clear(1)", "set.clear expects no arguments"),
        ("let x: int32 = unique.add(1)", "bool"),
        ("unique.append(1)", "Unknown collection member 'append'"),
        ("unique.pop()", "Unknown collection member 'pop'"),
        ("either_set.add(1)", "Cannot mutate frozen collection members of a junction"),
        ("either_set.remove(1)", "Cannot mutate frozen collection members of a junction"),
    ],
)
def test_invalid_set_calls_are_rejected(body: str, message: str) -> None:
    assert message in errors(body)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("counts.contains(1)", "int32"),
        ("counts.remove(1)", "int32"),
        ("counts.remove()", "expects 1 arguments, got 0"),
        ("counts.keys(1)", "map.keys expects no arguments"),
        ("counts.len(1)", "map.len expects no arguments"),
        ("let x: int32 = counts.remove('a')", "Option"),
        ("let x: list[string] = counts.values()", "list[int32]"),
        ("counts.add('a')", "Unknown map member 'add'"),
        ("either_map.remove('a')", "Cannot mutate frozen collection members of a junction"),
        ("either_map.clear()", "Cannot mutate frozen collection members of a junction"),
    ],
)
def test_invalid_map_calls_are_rejected(body: str, message: str) -> None:
    assert message in errors(body)


@pytest.mark.parametrize(
    "body", ["print('a' in counts)", "print(counts.contains(1, by=MapPart.Value))", "print(1 in [1])"]
)
def test_map_membership_searches_keys_unless_asked_for_values(body: str) -> None:
    # Coverage program: docs/examples/02-intermediate/08g-map-methods.sl
    analyze(body)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("print(1 in counts)", "Cannot check membership of int32 in map[string, int32]"),
        ("print(1 not in counts)", "Cannot check membership of int32 in map[string, int32]"),
        ("counts.contains('a', by=MapPart.Value)", "Argument 1 expects int32, got string"),
        ("counts.contains(1, by='values')", "'by' must be written as MapPart.Key or MapPart.Value"),
        ("counts.contains(1, 'Value')", "'by' must be written as MapPart.Key or MapPart.Value"),
        ("counts.contains(1, by=name)", "'by' must be written as MapPart.Key or MapPart.Value"),
        ("counts.contains(1, by=1)", "'by' must be written as MapPart.Key or MapPart.Value"),
        ("counts.contains(value=1)", "Unknown argument 'value'"),
    ],
)
def test_invalid_map_membership_is_rejected(body: str, message: str) -> None:
    # Coverage program: docs/examples/02-intermediate/08g-map-methods.sl
    assert message in errors(body)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("let n: int32 = counts.get('a')", "Cannot assign Option[int32] to int32"),
        ("counts.get(1)", "Argument 1 expects string, got int32"),
        ("counts.get(fallback=1)", "Missing required argument 'key'"),
        ("counts.get('a', 1, 2)", "expects 2 arguments, got 3"),
        ("counts.get('a', default=1)", "Unknown argument 'default'"),
        ("numbers.get(0, 'a')", "Argument 2 expects int32, got string"),
        ("numbers.get(0, 1, 2)", "expects 2 arguments, got 3"),
        ("numbers.get('a', 1)", "Argument 1 expects int64, got string"),
        ("numbers.get()", "expects 1 arguments, got 0: missing 'index'"),
    ],
)
def test_invalid_get_calls_are_rejected(body: str, message: str) -> None:
    # Coverage program: docs/examples/02-intermediate/08j-get-and-remove.sl
    assert message in errors(body)


def test_map_contains_mode_has_a_code() -> None:
    with pytest.raises(ExceptionGroup) as raised:
        analyze("counts.contains(1, by=name)")
    assert [error.code for error in raised.value.exceptions] == ["E0344"]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("name.contains(1)", "int32"),
        ("name.contains(c'a')", "char"),
        ("name.replace('a')", "expects 2 arguments, got 1"),
        ("name.trim('a')", "string.trim expects no arguments"),
        ("name.join(numbers)", "list[int32]"),
        ("name.join('abc')", "expects list[string]"),
        ("let x: int64 = name.find('a')", "Option"),
        ("let x: string = name.split('a')", "list[string]"),
        ("name.title()", "Unknown string member 'title'"),
        ("name.size", "Unknown string member 'size'"),
    ],
)
def test_invalid_string_calls_are_rejected(body: str, message: str) -> None:
    assert message in errors(body)


def test_set_keys_reject_conversions_that_merge_values() -> None:
    body = "let precise: set[float64] = {1.0}\nlet large: int64 = 1\n"

    assert "int64" in errors(body + "precise.add(large)")
    assert "int64" in errors(body + "precise.remove(large)")


@pytest.mark.parametrize("call", ["values.sort()", "if values.len() > 1:\n        values.sort()"])
def test_generic_sort_checks_the_element_of_each_call(call: str) -> None:
    analyze("any_order(numbers)", generic=call)
    assert "list.sort does not support element type Entry" in errors("any_order(entries)", generic=call)


def test_generic_call_inside_a_generic_function_is_checked_once_concrete() -> None:
    outer = "    values.sort()\n\nfn outer[T](values: list[T]) -> None:\n    any_order(values)"
    analyze("outer(numbers)", generic=outer.strip())
    assert "list.sort does not support element type Entry" in errors("outer(entries)", generic=outer.strip())


@pytest.mark.parametrize(
    ("declaration", "call", "message"),
    [
        ("const fixed: list[int32] = [1]", "fixed.append(2)", "constant list 'fixed'"),
        ("const fixed: list[int32] = [1]", "fixed.sort()", "constant list 'fixed'"),
        ("const fixed: set[int32] = {1}", "fixed.add(2)", "constant set 'fixed'"),
        ("const fixed: map[string, int32] = {'a': 1}", "fixed.set('b', 2)", "constant map 'fixed'"),
        ("const fixed: array[int32, 1] = ![1]", "fixed.set(0, 2)", "constant array 'fixed'"),
        ("const (fixed, _) = ([1], 2)", "fixed.clear()", "constant list 'fixed'"),
        ("let holder: Holder = Holder([1])", "holder.fixed.append(2)", "constant list 'fixed'"),
        ("let packed: Packed = Packed { items: [1] }", "packed.items.append(2)", "constant list 'items'"),
    ],
)
def test_constant_collections_reject_mutation(declaration: str, call: str, message: str) -> None:
    assert f"Cannot mutate {message}" in errors(f"{declaration}\n{call}")


def test_constant_names_accept_queries_and_object_changes() -> None:
    analyze(
        "const fixed: list[int32] = [1]\nprint(fixed.len())\nprint(fixed.contains(1))\n"
        "const holder: Holder = Holder([1])\nholder.open.append(2)"
    )


@pytest.mark.parametrize(
    "call",
    ["append(1)", "set(0, 1)", "insert(0, 1)", "remove(0)", "pop()", "sort()", "reverse()", "clear()"],
)
def test_junction_members_reject_mutation(call: str) -> None:
    assert "Cannot mutate frozen collection members of a junction" in errors(f"either.{call}")


def test_junction_members_accept_queries() -> None:
    analyze("print(either.contains(1))\nlet keys = either_map.keys()\nprint(either_map.len())")


def test_list_arguments_widen_to_the_element_type() -> None:
    analyze("let small: int32 = 1\nwide.set(0, small)\nwide.insert(0, small)\nprint(wide.contains(small))")


def test_a_type_of_the_module_with_the_name_of_the_map_part_wins() -> None:
    # Coverage program: docs/examples/02-intermediate/08g-map-methods.sl
    own = "values.len()\n\nenum MapPart:\n    Value\n    Third"
    analyze("let part: MapPart = MapPart.Third\nprint(counts.contains('a'))", own)
    with pytest.raises(ExceptionGroup) as raised:
        analyze("print(counts.contains(1, by=MapPart.Value))", own)
    (error,) = raised.value.exceptions
    assert "'by' must be written as MapPart.Key or MapPart.Value" in str(error)
    assert error.help == "This module has its own MapPart; give it another name"


def test_the_map_part_is_an_enum_as_every_other() -> None:
    # Coverage program: docs/examples/02-intermediate/08g-map-methods.sl
    analyze("let part = MapPart.Value\nprint(part == MapPart.Key)")
