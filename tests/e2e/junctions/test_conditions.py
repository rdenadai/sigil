"""A junction of `bool` as the condition of a loop, of a `match` arm or of an assertion."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


# docs/examples/03-advanced/18-junctions.sl: a junction collapses where a condition needs a `bool`.
def test_loops_guards_and_assertions_collapse_a_junction(tmp_path: Path) -> None:
    source = """class Point:
    pub x: int32
    fn new(x: int32):
        self.x = x
    fn above(self, limit: int32) -> bool:
        return self.x > limit
fn size(value: int32, limits: all[int32]) -> string:
    return match value:
        n if limits < n => 'above'
        0 if any(limits > 5, limits > 1) => 'zero'
        _ => 'other'
fn repeat[T](values: any[T], stop: T) -> int32:
    let steps: int32 = 0
    loop values != stop:
        steps := steps + 1
        if steps == 3:
            break
        values := any(stop, stop)
    return steps
fn main() -> None:
    let levels: any[int32] = any(1, 4)
    let i: int32 = 0
    loop levels > i:
        i := i + 1
    print(i)
    let points: all[Point] = all(Point(3), Point(2))
    loop points.above(i - 4) and (i < 9):
        i := i + 1
    print(i)
    print(size(9, all(1, 2)))
    print(size(0, all(2, 3)))
    print(size(0, all(1, 3)))
    print(repeat(any('a', 'b'), 'b'))
    match i:
        6 if levels == 4 => print('six')
        _ => print('not six')
    assert levels == 4
"""
    run_with_asan(tmp_path, source, "4\n6\nabove\nzero\nother\n1\nsix\n")


# docs/proposals/019-junctions.md: a place whose type holds a junction and other values takes both from one choice.
def test_a_choice_between_a_junction_and_another_value_of_the_place(tmp_path: Path) -> None:
    source = """effect Step:
    fn next() -> int32:
        ...
class Tag:
    pub text: string
    fn new(self, text: string) -> None:
        self.text = text
fn some(s: string) -> Option[any[int32]]:
    return s == 'q' ? any(1, 2) : None
fn mixed(s: string) -> Union[Option[any[int32]], bool]:
    return s == 'q' ? any(1, 2) : true
fn matched(s: string) -> Union[Option[any[int32]], bool]:
    return match s:
        'q' => any(1, 2)
        _ => true
fn modes(s: string) -> Union[Option[any[int32]], Option[all[int32]]]:
    return s == 'q' ? any(1, 2) : all(3, 4)
fn tags(n: int32) -> Union[Option[any[Tag]], string]:
    return n == 1 ? any(Tag(`x{n}`), Tag('z')) : n == 2 ? `b{n}` : any(Tag('k'), Tag('l'))
fn asked() -> Union[Option[any[int32]], string] & {Step}:
    return perform Step.next() == 1 ? any(perform Step.next(), 2) : 'other'
fn shown(v: Option[any[int32]]) -> None:
    print(v)
fn main() -> None:
    print(some('q'))
    print(some('z'))
    print(`{mixed('q') is bool} {mixed('z') is bool} {matched('q') is bool} {matched('z') is bool}`)
    for name in ['q', 'z']:
        match modes(name):
            x: Option[any[int32]] => print(x)
            x: Option[all[int32]] => print(x)
    for n in [1, 2, 3]:
        match tags(n):
            x: string => print(x)
            x: Option[any[Tag]] => print((x ?? any(Tag(''), Tag(''))).text)
    let n = 1
    shown(n == 1 ? any(5, 6) : None)
    let xs: list[Union[Option[any[int32]], string]] = [n == 1 ? any(1, 2) : 'a', n == 2 ? any(1, 2) : 'a']
    for x in xs:
        print(x is string)
    let last = handle asked():
        effect Step.next():
            let one = resume 5
            print(one is string)
            return resume 1
    print(last is string)
"""
    expected = """any(1, 2)
None
false true false true
any(1, 2)
all(3, 4)
any('x1', 'z')
b2
any('k', 'l')
any(5, 6)
false
true
true
false
false
"""
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize("place", ["", ": any[int32]", ": Option[int32]"])
def test_a_place_without_both_types_rejects_the_choice(tmp_path: Path, place: str) -> None:
    source = f"fn main() -> None:\n    let n = 1\n    let a{place} = n == 1 ? any(1, 2) : 3\n"
    result = run_program(tmp_path, source)
    assert "error[E0382]: Ternary branches must both be junctions or both be scalar values" in result.stderr
