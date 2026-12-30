"""A static method, and a function behind a module, run for each member of a junction as a function does."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


# docs/proposals/019-junctions.md
pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEAD = """protocol Maker:
    static fn make(text: string) -> string
class Door:
    pub name: string = 'door'
    pub static fn wide(size: int32) -> bool:
        return size > 1
    pub static fn label(v: Union[int32, string], end: string = '.') -> string:
        return v is string ? `s{v}{end}` : `n{v}{end}`
    pub static fn maybe(v: Option[string]) -> string:
        return v ?? 'none'
    pub static fn same[T](v: T) -> T:
        return v
    pub static fn say(v: string) -> None:
        print(v)
    pub static fn count(v: any[int32]) -> int32:
        return 7
    pub static fn make(text: string) -> string:
        return `made {text}`
    pub static fn both() -> None:
        print(Self.label(any(1, `a{1}`)))
    pub fn inside(self) -> None:
        print(Self.maybe(any(`i{1}`, None)))
class Gate(Door):
    pub size: int32 = 0
class Box[T]:
    pub v: T
    fn new(self, v: T) -> None:
        self.v = v
    pub static fn wrap(v: T) -> Box[T]:
        return Box(v)
    pub static fn pair[U](v: T, u: U) -> string:
        return `{v}{u}`
class Words(Box[string]):
    pub size: int32 = 0
"""


def test_a_static_method_runs_for_each_member(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let n = 1
    print(Door.wide(any(1, 2)))
    print(Door.wide(all(1, 2)))
    print(any(1, 2) |> Door.wide)
    print(Door.label(any(n, `a{n}`), any('!', `?{n}`)))
    print(Door.label(end=any('!', `?{n}`), v=n))
    print(Door.label(any(n, `a{n}`)))
    print(Door.maybe(any(all(`a{n}`, None), all('b'))))
    print(Door.same(any(`a{n}`, `b{n}`)))
    Door.say(any(`a{n}`, 'b'))
    if Door.wide(any(1, 2)):
        print('open')
    print(Door.count(any(1, 2)))
"""
    expected = """any(false, true)
all(false, true)
any(false, true)
any('n1!', 'n1?1', 'sa1!', 'sa1?1')
any('n1!', 'n1?1')
any('n1.', 'sa1.')
any(all('a1', 'none'), all('b'))
any('a1', 'b1')
a1
b
open
7
"""
    run_with_asan(tmp_path, HEAD + source, expected)


def test_self_a_derived_class_and_a_generic_class_name_the_static_method(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let n = 1
    Door.both()
    Door().inside()
    print(Gate.maybe(any(`g{n}`, None)))
    print(Box[string].wrap(any(`a{n}`, 'b')).v)
    print(Words.wrap(any(`w{n}`, 'b')).v)
"""
    expected = "any('n1.', 'sa1.')\nany('i1', 'none')\nany('g1', 'none')\nany('a1', 'b')\nany('w1', 'b')\n"
    run_with_asan(tmp_path, HEAD + source, expected)


def test_a_type_parameter_names_the_static_method(tmp_path: Path) -> None:
    source = """protocol Reads:
    static fn parse(text: string) -> Result[Self, string]
fn made[T: Maker](x: T) -> None:
    print(T.make(any(`x{1}`, 'y')))
fn paired[T](x: T) -> None:
    print(Box[T].pair(x, any(1, 2)))
fn kind[T](x: Union[T, string]) -> string:
    return x is string ? 's' : 't'
fn kinds[T](x: T) -> None:
    print(kind[T](any(x, `a{1}`)))
fn read[T: Reads](x: T) -> None:
    for item in T.parse(any(`1`, 'y')):
        print('read')
fn main() -> None:
    made(Door())
    paired(`p{1}`)
    kinds(1)
    read(1)
"""
    expected = "any('made x1', 'made y')\nany('p11', 'p12')\nany('t', 's')\nread\nread\n"
    run_with_asan(tmp_path, HEAD + source, expected)


def test_the_members_can_perform_an_effect(tmp_path: Path) -> None:
    source = """effect Ask:
    fn next() -> int32:
        ...
fn work[T: Maker](x: T) -> string & {Ask}:
    let label = Door.label(any(perform Ask.next(), `a{1}`))
    let made = T.make(any(`x{perform Ask.next()}`, 'y'))
    print(label)
    print(made)
    return `end{1}`
fn main() -> None:
    let r = handle work(Door()):
        effect Ask.next():
            let once = resume 3
            return resume 4
    print(r)
"""
    expected = "".join(f"any('n{a}.', 'sa1.')\nany('made x{b}', 'made y')\n" for a in (3, 4) for b in (3, 4))
    run_with_asan(tmp_path, HEAD + source, f"{expected}end1\n")


def test_a_call_through_a_module_runs_for_each_member(tmp_path: Path) -> None:
    (tmp_path / "doors.sl").write_text("""export class Door:
    pub t: string
    fn new(self, t: string) -> None:
        self.t = t
    pub static fn label(v: Union[int32, string]) -> string:
        return v is string ? `s{v}` : `n{v}`
export class Box[T]:
    pub v: int32 = 0
    pub static fn show(v: Option[T]) -> string:
        return `{v}`
export fn label(v: Union[int32, string], end: int32 = 3) -> string:
    return v is string ? `s{end}` : `n{end}`
export fn same[T](v: T) -> T:
    return v
export type Size = int32 where value > 0
export let next = lambda v: int32 -> int32 => v + 1
""")
    source = """import doors as doors
from doors import next as advance
import std.numbers.math as math
fn main() -> None:
    let n = 1
    print(doors.Door.label(any(n, `a{n}`)))
    print(doors.Box[string].show(any(`a{n}`, None)))
    print(doors.label(any(n, `a{n}`)))
    print(doors.label(end=any(1, 2), v=n))
    print(doors.same(any(`a{n}`, `b{n}`)))
    print(doors.Door(any(`a{n}`, `b{n}`)).t)
    print(doors.next(any(1, 2)))
    print(advance(any(2, 3)))
    print(doors.Door.new(any(`a{n}`, `b{n}`)).t)
    print(doors.Size(any(1, n)))
    print(math.sqrt(any(1.0, 4.0)))
"""
    expected = """any('n1', 'sa1')
any('a1', 'None')
any('n3', 's3')
any('n1', 'n2')
any('a1', 'b1')
any('a1', 'b1')
any(2, 3)
any(3, 4)
any('a1', 'b1')
any(1, 1)
any(1, 2)
"""
    run_with_asan(tmp_path, source, expected)


def test_new_on_a_class_is_a_call_of_the_class(tmp_path: Path) -> None:
    source = """class Named:
    pub t: string
    pub size: int32
    fn new(self, t: string, size: int32 = 2) -> None:
        self.t = t
        self.size = size
    pub static fn twin(t: string) -> Self:
        return Self.new(t, 9)
class Sub(Named):
    pub static fn one() -> int32:
        return 1
fn boxed[T](x: T) -> T:
    return Box[T].new(x).v
fn main() -> None:
    let n = 1
    print(Named.new(`a{n}`).t)
    print(Named.new(any(`a{n}`, 'b')).t)
    print(Named.new(size=any(1, 2), t='c').size)
    print(Named.new(any(all(`a{n}`, 'b'), all('c'))).t)
    print(Sub.new(any(`s{n}`, 'b')).t)
    print(Named.twin(`t{n}`).size)
    print(Box[string].new(any(`x{n}`, 'y')).v)
    print(boxed(`z{n}`))
"""
    expected = "a1\nany('a1', 'b')\nany(1, 2)\nany(all('a1', 'b'), all('c'))\nany('s1', 'b')\n9\nany('x1', 'y')\nz1\n"
    run_with_asan(tmp_path, HEAD + source, expected)


REFINED = """type Size = int32 where value > 0
type Name = string where value.len() > 0
fn next(size: Size) -> int32:
    return size + 1
class Door:
    pub t: int32 = 0
    pub static fn sized(v: int32) -> Size:
        return Size(v)
    pub fn made(self, v: int32) -> Size:
        return Size(v)
"""


def test_a_refined_type_checks_each_member(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let n = 1
    let sizes: any[Size] = Size(any(n, 2))
    print(sizes)
    print(next(sizes))
    print(sizes + 1)
    print(Size(any(all(1, 2), all(3))))
    print(Name(any(`a{n}`, 'b')))
    let same: any[Size] = Door.sized(any(1, 2))
    let made: any[Size] = Door().made(any(1, 2))
    let many: any[Size] = any(Door(), Door()).made(1)
    print(next(same))
    print(next(made))
    print(next(many))
    for item in Size.from(any(1, n - 1)):
        print('checked')
"""
    expected = """any(1, 2)
any(2, 3)
any(2, 3)
any(all(1, 2), all(3))
any('a1', 'b')
any(2, 3)
any(2, 3)
any(2, 2)
checked
checked
"""
    run_with_asan(tmp_path, REFINED + source, expected)


def test_a_refined_type_stops_the_program_at_a_member_that_is_not_valid(tmp_path: Path) -> None:
    source = "fn main() -> None:\n    let n = 0\n    print(Size(any(1, n)))\n"
    result = run_program(tmp_path, REFINED + source)
    assert result.returncode != 0
    assert "contract violated: Size requires value > 0" in result.stderr
