"""The guard of a match arm narrows the names that it tests: docs/examples/01-basics/03b-optional-values.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_managed_values(tmp_path: Path) -> None:
    """Options, unions, bindings, fields, closures and generics; an arm can also assign the name."""
    source = """class Folder:
    pub name: string
    pub next: Option[Folder]
    fn new(name: string, next: Option[Folder] = None):
        self.name = name
        self.next = next

record Point:
    name: string
    tags: list[string]

enum Mode:
    Fast
    Slow { n: Option[string] }

fn opt(n: int32, x: Option[string]) -> string:
    return match n:
        1 if x is not None => x
        2 if x is None => 'none'
        3 if x is not None and x.len() > 2 => `{x} {x.len()}`
        _ => 'rest'

fn rest(x: Union[int32, list[string]]) -> string:
    return `rest {x}`

fn uni(n: int32, x: Union[int32, string, list[string]]) -> string:
    return match n:
        1 if x is string => x
        2 if x is not string => rest(x)
        3 if x is list[string] => x.get(0)
        _ => 'rest'

fn bound(x: Option[string]) -> string:
    return match x:
        v if v is not None => `{v}{v.len()}`
        _ => 'none'

fn inner(m: Mode) -> string:
    return match m:
        Slow { n: n } if n is not None => `{n} {n.len()}`
        Slow { n: _ } => 'slow'
        Fast => 'fast'

fn statement(n: int32, x: Option[list[string]]) -> int64:
    match n:
        1 if x is not None => x.append('new')
        _ => print('nothing')
    return x is not None ? x.len() : 0

fn assigned(n: int32, start: Option[string]) -> Option[string]:
    let x = start
    match n:
        1 if x is not None => x := `{x}{x.len()}`
        2 if x is not None => x := None
        _ => x := 'other'
    return x

fn emptied(n: int32, start: Option[string]) -> string:
    let x = start
    if x is None:
        return 'none'
    match n:
        1 if x.len() > 2 => x := None
        _ => print(x)
    return x ?? 'emptied'

fn later(n: int32, x: Option[string]) -> Callable[string]:
    return match n:
        1 if x is not None => lambda => `{x} {x.len()}`
        _ => lambda => 'no'

fn both(n: int32, p: Option[Point], f: Option[Folder]) -> string:
    return match n:
        1 if p is not None and f is not None => `{p.name} {p.tags} {f.name}`
        2 if p is None or p.tags.len() == 0 => 'empty'
        3 if not (f is None) => f.next?.name ?? 'top'
        _ => 'rest'

fn generic[T](n: int32, x: Option[T], other: T) -> T:
    return match n:
        1 if x is not None => x
        _ => other

fn part(n: int32, x: Union[int32, string, bool]) -> string:
    return match n:
        1 if x is Union[int32, bool] => `{x}` 
        1 => x is string ? x : '?'
        _ => 'rest'

fn main() -> None:
    let a: Option[string] = `a{1}bc`
    for n in 1..5:
        print(opt(n, a))
        print(opt(n, None))
        print(uni(n, 'text'))
        print(uni(n, 7))
        print(uni(n, ['x', 'y']))
        print(assigned(n, a))
        print(assigned(n, None))
        let (one, two) = (later(n, a), later(n, None))
        print(one())
        print(two())
        let f = Folder('home', Folder('up'))
        print(both(n, Point { name: 'p', tags: ['t'] }, f))
        print(both(n, None, None))
        print(generic(n, a, 'o'))
        print(generic(n, 4, 5))
        print(part(n, 1))
        print(part(n, 's'))
        print(part(n, true))
    print(bound(a))
    print(bound(None))
    print(inner(Mode.Slow { n: a }))
    print(inner(Mode.Slow { n: None }))
    print(inner(Mode.Fast))
    print(statement(1, ['q']))
    print(statement(1, None))
    print(statement(2, ['q']))
    print(emptied(1, a))
    print(emptied(2, a))
"""
    expected = """\
a1bc
rest
text
rest
rest
a1bc4
other
a1bc 4
no
p [t] home
rest
a1bc
4
1
s
true
rest
none
rest
rest 7
rest [x, y]
None
other
no
no
rest
empty
o
5
rest
rest
rest
a1bc 4
rest
rest
rest
x
other
other
no
no
up
rest
o
5
rest
rest
rest
rest
rest
rest
rest
rest
other
other
no
no
rest
rest
o
5
rest
rest
rest
a1bc4
none
a1bc 4
slow
fast
2
nothing
0
nothing
1
emptied
a1bc
a1bc
"""
    run_with_asan(tmp_path, source, expected)


def test_effectful_code(tmp_path: Path) -> None:
    """The name is the value on both sides of a `perform` in the arm, and the second run aborts inside of one."""
    source = """effect Ask:
    fn word(n: int32) -> Option[string]:
        ...

fn told(n: int32, x: Option[string]) -> string & {Ask}:
    let y = perform Ask.word(n)
    return match n:
        1 if x is not None => `{x} {x.len()} {perform Ask.word(5)}`
        2 if y is not None and x is not None => `{y}{x}{perform Ask.word(6)}{y.len()}{x.len()}`
        3 if perform Ask.word(3) is None => 'none'
        4 if x is not None => x
        _ => 'rest'

fn shadow(n: int32) -> string & {Ask}:
    let x: Option[string] = perform Ask.word(n)
    if n > 0:
        let x: Option[list[string]] = [`l{n}`]
        match n:
            1 if x is not None => x.append(perform Ask.word(1) ?? '')
            _ => print('no')
        print(x)
    match n:
        3 if x is not None => x := `{x}{perform Ask.word(3)}{x.len()}`
        _ => x := None
    return match x:
        v if v is not None => `{v}{perform Ask.word(9)}{v.len()}`
        _ => 'none'

fn uni(n: int32, x: Union[int32, string, list[string]]) -> string & {Ask}:
    return match n:
        1 if x is string => `{x}{perform Ask.word(1)}{x.len()}`
        2 if x is not string => `{perform Ask.word(2)}{x}`
        _ => 'rest'

fn all_of() -> string & {Ask}:
    for n in 1..5:
        print(told(n, `x{n}`))
        print(told(n, None))
        print(shadow(n))
        print(uni(n, `u{n}`))
        print(uni(n, [`u{n}`]))
    return 'done'

fn run(limit: int32) -> string:
    return handle all_of():
        effect Ask.word(n):
            if n > limit:
                return abort 'stop'
            return resume (n == 4 ? None : `w{n}`)

fn main() -> None:
    print(run(10))
    print(run(5))
"""
    expected = """\
x1 2 w5
rest
[l1, w1]
none
u1w12
rest
w2x2w622
rest
no
[l2]
none
rest
w2[u2]
rest
rest
no
[l3]
w3w32w95
rest
rest
x4
rest
no
[l4]
none
rest
rest
done
x1 2 w5
rest
[l1, w1]
none
u1w12
rest
stop
"""
    run_with_asan(tmp_path, source, expected)
