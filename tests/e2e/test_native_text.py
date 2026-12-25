"""The text of values in `print`, `string` and interpolation, and the core protocols as bounds."""

import signal
from pathlib import Path

import pytest

from tests.e2e.native_harness import asan_binary, require_asan, run_asan_binary, run_program, run_with_asan

# Coverage: docs/examples/03-advanced/16e-text-of-values.sl

PROGRAMS = {
    "records": (
        """
record Point:
    x: int32
    y: float64
record Line:
    name: string
    from_: Point
    tags: list[string]
    mark: char
    c: int32 = 1
record Empty:
    z: int32
fn main() -> None:
    let p = Point { x: 1, y: 2.5 }
    print(p)
    print(string(p))
    print(`p={p}`)
    let l = Line { name: `n{1}`, from_: p, tags: ['a', 'b'], mark: char('q') }
    print(l)
    print([p, p])
    print({'k': l})
    print(p.to_string())
    let five = 5
    print(five.to_string())
""",
        """\
Point { x: 1, y: 2.5 }
Point { x: 1, y: 2.5 }
p=Point { x: 1, y: 2.5 }
Line { name: n1, from_: Point { x: 1, y: 2.5 }, tags: [a, b], mark: 'q', c: 1 }
[Point { x: 1, y: 2.5 }, Point { x: 1, y: 2.5 }]
{k: Line { name: n1, from_: Point { x: 1, y: 2.5 }, tags: [a, b], mark: 'q', c: 1 }}
Point { x: 1, y: 2.5 }
5
""",
    ),
    "options_and_results": (
        """
fn half(x: int32) -> Result[int32, string]:
    if x % 2 == 0:
        return Ok(x // 2)
    return Err(`odd {x}`)
fn get(x: int32) -> Option[string]:
    if x > 0:
        return `s{x}`
    return None
fn main() -> None:
    print(half(4))
    print(half(3))
    print(get(1))
    print(get(0))
    print(string(get(2)))
    print(`{get(3)} {half(5)}`)
    let o: Option[string] = 'a'
    print(o)
    let t: tuple[Option[int32], bool] = (None, true)
    print(t)
    print(string([1, 2]))
    print(string({'a': 1}))
    print(string((1,)))
    print(string({1}))
    print(string(complex(1.0, 2.0)))
    let n: Result[None, string] = Ok(None)
    print(n)
""",
        """\
Ok(2)
Err(odd 3)
s1
None
s2
s3 Err(odd 5)
a
(None, true)
[1, 2]
{a: 1}
(1,)
{1}
1+2i
Ok(None)
""",
    ),
    "classes": (
        """
class Plain:
    pub x: int32 = 1
class Named:
    text: string
    fn new(text: string):
        self.text = text
    pub fn to_string(self) -> string:
        print('called')
        return `<{self.text}>`
class Sub(Named):
    fn new():
        super(`sub {1}`)
    pub override fn to_string(self) -> string:
        return `[{self.text}]`
class Box[T]:
    pub held: T
    fn new(held: T):
        self.held = held
    pub fn to_string(self) -> string:
        return `Box({self.held})`
fn main() -> None:
    print(Plain())
    print(Named('a'))
    let s: Named = Sub()
    print(s)
    print([s, Named('b')])
    print(string(s))
    print(string([Plain()]))
    print(`{Named('c')} {Plain()} {s}`)
    print(Box(3))
    print([Box(`x{1}`)])
    print(Plain().to_string())
    let o: Option[Named] = s
    print(o)
""",
        """\
Plain
called
<a>
[sub 1]
called
[[sub 1], <b>]
[sub 1]
[Plain]
called
<c> Plain [sub 1]
Box(3)
[Box(x1)]
Plain
[sub 1]
""",
    ),
    "bounds_of_built_in_types": (
        """
fn show[T: Stringable](value: T) -> string:
    return value.to_string()
fn both[T: Stringable](value: T) -> string:
    print(value)
    return `{value}|{string(value)}`
fn size[T: Sized](value: T) -> int64:
    return len(value) + value.len()
fn free[T](value: T) -> string:
    print(value)
    return string(value)
record P:
    x: int32
class C:
    pub fn len(self) -> int64:
        return 9
fn main() -> None:
    print(show(1))
    print(show('t'))
    print(show(`t{1}`))
    print(show(true))
    print(show(1.5))
    print(show(byte(200)))
    print(show([1]))
    print(show(P { x: 1 }))
    print(show(C()))
    print(both('q'))
    print(both(byte(200)))
    print(both(`s{1}`))
    print(both([P { x: 1 }]))
    print(size('abc'))
    print(size([1, 2]))
    print(size((1, 2, 3)))
    print(size({1: 2}))
    print(size(C()))
    print(free(1))
    let o: Option[int32] = 3
    print(free(o))
""",
        """\
1
t
t1
true
1.5
200
[1]
P { x: 1 }
C
q
q|q
200
200|200
s1
s1|s1
[P { x: 1 }]
[P { x: 1 }]|[P { x: 1 }]
6
4
6
2
18
1
1
3
3
""",
    ),
    "protocol_values": (
        """
record P:
    x: int32
class C:
    pub y: int32 = 0
class D:
    pub fn to_string(self) -> string:
        return `d{1}`
fn show(value: Stringable) -> string:
    return value.to_string()
protocol Shape(Stringable):
    fn area(self) -> int32
class Sq:
    pub fn area(self) -> int32:
        return 4
fn main() -> None:
    print(show(P { x: 1 }))
    print(show(C()))
    print(show(D()))
    let all_of: list[Stringable] = [P { x: 2 }, C(), D()]
    print(all_of)
    print(all_of.get(2))
    let s: Shape = Sq()
    print(s)
    print(show(s))
    print(`{s}`)
""",
        """\
P { x: 1 }
C
d1
[P { x: 2 }, C, d1]
d1
Sq
Sq
Sq
""",
    ),
    "unions": (
        """
record P:
    x: int32
fn main() -> None:
    let u: Union[int32, string, P] = `u{1}`
    print(u)
    let v: Union[int32, string, P] = P { x: 1 }
    print([u, v])
    print(string(u))
""",
        """\
u1
[u1, P { x: 1 }]
u1
""",
    ),
    "complex_numbers": (
        """
fn show[T](value: T) -> string:
    return string(value)
record Z:
    c: complex
fn main() -> None:
    print(string(complex(1.0, 2.0)))
    print(show(complex(1.0, 2.0)))
    print(Z { c: complex(1.0, 3.0) })
    let o: Option[complex] = complex(1.0, 2.0)
    print(o)
    let t = (complex(1.0, 2.0), 1)
    print(string(t))
    let u: Union[complex, string] = complex(1.0, 2.0)
    print(string(u))
""",
        """\
1+2i
1+2i
Z { c: 1+3i }
1+2i
(1+2i, 1)
1+2i
""",
    ),
    "temporaries": (
        """
record Z:
    c: complex
    s: string
fn make() -> Z:
    return Z { c: complex(1.0, 3.0), s: `a{1}` }
fn main() -> None:
    print(make())
    print(string(make()))
    print(make().c)
    print(string(make().c))
    let zs = [`a{1}`, `b{2}`]
    print(string(zs.get(0)))
    print(string(make()).len())
    print(make().s.to_string())
    print(make().to_string())
    let z = make()
    print(`{z} {make()} {z.c} {z.s}`)
""",
        """\
Z { c: 1+3i, s: a1 }
Z { c: 1+3i, s: a1 }
1+3i
1+3i
a1
20
a1
Z { c: 1+3i, s: a1 }
Z { c: 1+3i, s: a1 } Z { c: 1+3i, s: a1 } 1+3i a1
""",
    ),
    "protocols_of_the_program": (
        """
protocol Text:
    fn to_string(self) -> string
protocol Measured:
    fn len(self) -> int64
protocol Both(Stringable, Sized):
    pass
fn f[T: Text](x: T) -> string:
    return x.to_string()
fn g[T: Measured](x: T) -> int64:
    return x.len()
fn h[T: Both](x: T) -> string:
    return `{x} {x.len()} {len(x)}`
fn k[T: Stringable & Sized](x: T) -> string:
    return `{x} {x.len()} {len(x)}`
record R:
    a: int32
fn main() -> None:
    print(f(1))
    print(f(R { a: 1 }))
    print(g([1]))
    print(h('abc'))
    print(k({'a': 1}))
    print(k((1, 2)))
    let t: Text = R { a: 2 }
    print(t.to_string())
    print(t)
""",
        """\
1
R { a: 1 }
1
abc 3 3
{a: 1} 1 1
(1, 2) 2 2
R { a: 2 }
R { a: 2 }
""",
    ),
    "nested_values": (
        """
record P:
    x: Option[int32]
    r: Result[string, int32]
fn main() -> None:
    let m: map[string, list[Option[P]]] = {'k': [P { x: 1, r: Ok(`v{1}`) }, None]}
    print(m)
    print(string(m).len())
    let t: tuple[string, ...] = ('a', 'b')
    print(t.to_string())
    print(t.len())
    let e: list[int32] = []
    print(string(e))
    let nested: list[list[string]] = [['a'], [`b{1}`]]
    print(`{nested}`)
    let f = 1.5
    print(f.to_string())
    print('x'.to_string())
    print([1, 2].to_string())
    print((1, 2).len())
""",
        """\
{k: [P { x: 1, r: Ok(v1) }, None]}
34
(a, b)
2
[]
[[a], [b1]]
1.5
x
[1, 2]
2
""",
    ),
    "fields_named_as_the_methods": (
        """
class A:
    pub to_string: int32 = 1
    pub len: int32 = 2
record B:
    to_string: int32
    len: int32
fn main() -> None:
    print(A())
    print(A().len)
    let b = B { to_string: 1, len: 4 }
    print(b)
    print(b.len + b.to_string)
""",
        """\
A
2
B { to_string: 1, len: 4 }
5
""",
    ),
    "junctions": (
        """
fn main() -> None:
    let j = 1 | 2
    print(j)
    print(string(j))
    print(j.to_string())
""",
        """\
3
3
3
""",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_text_of(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, source, expected)


def test_a_backslash_before_an_interpolation(tmp_path: Path) -> None:
    result = run_program(
        tmp_path, "fn main() -> None:\n    let name = 'x'\n    print(`a \\\\{name} \\\\\\{name\\} \\\\`)\n"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "a \\x \\{name} \\\n"


def test_the_text_of_a_none(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
@derive(Stringable)
class Keeper:
    pub kept: None
    pub count: int64

    fn new(kept: None, count: int64):
        self.kept = kept
        self.count = count

fn show[T](value: T) -> string:
    return `<{value}>`

fn main() -> None:
    let keeper = Keeper(print('made'), 3)
    print(keeper)
    print(keeper.kept)
    print(`{keeper.kept} {string(keeper.kept) == 'None'} {show(None)}`)
""",
        "made\nKeeper { kept: None, count: 3 }\nNone\nNone true <None>\n",
    )


def test_an_empty_text_works_everywhere(tmp_path: Path) -> None:
    # Its bytes were at a null address, which memcpy, memcmp, memchr and fwrite do not take, not even for zero bytes.
    source = """
import std.files.fs as fs

fn main() -> None:
    let empty = ' '.trim()
    print(empty)
    print(empty == `{empty}`)
    print([empty, 'a', empty])
    print(empty.join([empty, 'a', empty]))
    print({empty: 1}.get(empty) ?? 0)
    print(fs.exists(empty))
    match fs.read_text(empty):
        Err(error) => print(error.message)
        _ => print('read')
    print(int32(empty))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    expected = "\ntrue\n[, a, ]\na\n1\nfalse\nread_text '': Invalid argument\n"
    assert (result.returncode, result.stdout) == (-signal.SIGABRT, expected)
    assert result.stderr == "cannot parse '' as int32\n  --> program.sl:15:11\n"
    require_asan()
    checked = run_asan_binary(asan_binary(tmp_path, tmp_path / "build/program.ll"))
    assert (checked.returncode, checked.stdout, checked.stderr) == (result.returncode, result.stdout, result.stderr)
