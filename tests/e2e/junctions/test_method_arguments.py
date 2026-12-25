"""The arguments of a method call on a junction, which is analyzed once for each member."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


# docs/examples/03-advanced/18-junctions.sl: a method call runs for each member with the same arguments.
def test_a_method_call_takes_a_match_and_a_call_with_named_arguments(tmp_path: Path) -> None:
    source = """class Tag:
    pub text: string
    fn new(text: string):
        self.text = text
    fn around(self, value: string) -> string:
        return `{self.text}{value}`
fn join(a: string, b: string = 'b') -> string:
    return `({a}{b})`
fn main() -> None:
    let tags: any[Tag] = any(Tag('x'), Tag('y'))
    print(tags.around(join('a', b='c')))
    print(tags.around(match 1:
        n if n > 3 => join('a')
        _ => '1'))
    print(tags[0].around(any(join(b='d', a='e'), 'f')))
"""
    run_with_asan(tmp_path, source, "any('x(ac)', 'y(ac)')\nany('x1', 'y1')\nany('x(ed)', 'xf')\n")


# docs/proposals/019-junctions.md#comparison-and-operators: an argument that takes one value runs the call per member.
def test_a_method_of_a_collection_runs_for_each_member(tmp_path: Path) -> None:
    source = """class Tag:
    pub text: string
    fn new(self, text: string) -> None:
        self.text = text
    fn equals(self, other: Tag) -> bool:
        return self.text == other.text
fn made() -> list[string]:
    print('made')
    return ['a', 'b']
fn held(xs: list[int32], a: int32) -> any[bool]:
    return xs.contains(any(a, 1))
fn has[T](xs: list[T], a: T, b: T) -> bool:
    if xs.contains(all(a, b)):
        return true
    return false
fn main() -> None:
    let xs = [1, 2, 3]
    print(xs.contains(any(1, 9)))
    print(xs.contains(all(1, 9)))
    print(xs.contains(any(all(1, 2), all(1, 9))))
    print(xs.get(any(0, 2)))
    print(made().contains(any('b', 'z')))
    print({1, 2}.contains(any(2, 9)))
    print(![1, 2].contains(any(2, 9)))
    let ages = {'ana': 1}
    print(ages.contains(any('ana', 'bia')))
    print(ages.contains(any(1, 7), by=MapPart.Value))
    let more: tuple[int32, ...] = (1, 2)
    print(more.contains(any(2, 7)))
    print('banana'.contains(any('nan', 'x')))
    print([Tag('a')].contains(any(Tag('a'), Tag('b'))))
    print(held(xs, 8))
    print(has(['a', 'b'], 'a', 'b'))
    print(has(['a', 'b'], 'a', 'c'))
"""
    expected = """any(true, false)
all(true, false)
any(all(true, true), all(true, false))
any(1, 3)
made
any(true, false)
any(true, false)
any(true, false)
any(true, false)
any(true, false)
any(true, false)
any(true, false)
any(true, false)
any(false, true)
true
false
"""
    run_with_asan(tmp_path, source, expected)


def test_a_method_that_changes_a_collection_takes_no_junction(tmp_path: Path) -> None:
    result = run_program(tmp_path, "fn main() -> None:\n    let xs = [1]\n    xs.append(any(1, 2))\n")
    assert "error[E0307]: Argument 1 expects int32, got any[int32, int32]" in result.stderr


def test_a_method_of_a_junction_takes_a_variant(tmp_path) -> None:
    # Coverage program: docs/examples/03-advanced/18-junctions.sl
    source = """enum Color:
    Red
    Blue

class Shelf:
    color: Color

    pub fn new(color: Color) -> Shelf:
        self.color = color

    pub fn has(self, color: Color) -> bool:
        return self.color == color

fn main() -> None:
    print(any([Color.Red], [Color.Blue]).contains(Color.Red))
    let shelves = all(Shelf(Color.Red), Shelf(Color.Red))
    print(shelves.has(color=Color.Red))
"""
    run_with_asan(tmp_path, source, "any(true, false)\nall(true, true)\n")
