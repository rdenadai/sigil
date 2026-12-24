"""A union, Option or Result takes a collection of objects where it has a collection of a protocol (#405)."""

import pytest

from tests.e2e.native_harness import run_with_asan

pytestmark = pytest.mark.e2e

_DECLARATIONS = """
class City:
    pub name: string = 'Rome'
class Capital(City):
    pub people: int32 = 3
record Point:
    name: string
protocol Named:
    name: string
protocol Sized2:
    size: int32
fn first(names: list[Named]) -> string:
    for item in names:
        return item.name
    return 'none'
"""


@pytest.mark.parametrize(
    ("source", "value", "target", "read"),
    [
        ("set[City]", "{City()}", "set[Named]", "for item in part:\n        return item.name"),
        ("list[City]", "[City(), City()]", "list[Named]", "return first(part)"),
        ("list[Capital]", "[Capital()]", "list[Named]", "return first(part)"),
        (
            "map[string, City]",
            "{'a': City()}",
            "map[string, Named]",
            "for item in part.values():\n        return item.name",
        ),
        ("tuple[City, int32]", "(City(), 1)", "tuple[Named, int32]", "let (item, _) = part\n    return item.name"),
        ("tuple[City, ...]", "(City(), City())", "tuple[Named, ...]", "for item in part:\n        return item.name"),
        ("list[list[City]]", "[[City()]]", "list[list[Named]]", "for item in part:\n        return first(item)"),
        ("list[Point]", "[Point { name: 'Rome' }]", "list[Named]", "return first(part)"),
    ],
)
def test_collection_becomes_the_protocol_member(tmp_path, source, value, target, read):
    program = f"""{_DECLARATIONS}
fn read(part: {target}) -> string:
    {read}
    return 'none'
fn show(held: Union[{target}, set[Sized2], int32]) -> string:
    return match held:
        part: {target} => read(part)
        _ => 'other'
fn widen(value: Union[{source}, int32]) -> Union[{target}, set[Sized2], int32]:
    return value
fn main() -> None:
    let value: {source} = {value}
    let either: Union[{source}, int32] = value
    let held: Union[{target}, set[Sized2], int32] = value
    print(show(held))
    held := either
    print(show(held))
    print(show(value))
    print(show(widen(either)))
    held := 1
    print(show(held))
    let listed: list[Union[{source}, int32]] = [value, 2]
    let widened: list[Union[{target}, set[Sized2], int32]] = listed
    for item in widened:
        print(show(item))
"""
    run_with_asan(tmp_path, program, "Rome\nRome\nRome\nRome\nother\nRome\nother\n")


def test_option_and_result_of_a_collection(tmp_path):
    program = f"""{_DECLARATIONS}
fn maybe(cities: list[City]) -> Option[list[Named]]:
    return cities
fn either(cities: Union[set[City], int32]) -> Result[Union[set[Named], int32], string]:
    return Ok(cities)
fn size(held: Union[set[Named], int32]) -> int64:
    return match held:
        part: set[Named] => len(part)
        _ => int64(0)
fn main() -> None:
    let cities = [City()]
    let found = maybe(cities)
    print(first(found ?? []))
    let nothing: Option[Union[list[City], int32]] = None
    let some: Option[Union[list[City], int32]] = cities
    let wide: Option[Union[list[Named], int32]] = nothing
    let other: Option[Union[list[Named], int32]] = some
    print(wide is None)
    print(other is None)
    other := wide
    print(other is None)
    match either({{City()}}):
        Ok(part) => print(size(part))
        Err(text) => print(text)
"""
    run_with_asan(tmp_path, program, "Rome\ntrue\nfalse\ntrue\n1\n")


def test_number_collection_widens_its_elements(tmp_path):
    program = """
fn main() -> None:
    let small: list[int32] = [1, 2]
    let held: Union[list[int64], bool] = small
    small.append(3)
    print(held)
"""
    run_with_asan(tmp_path, program, "[1, 2]\n")
