"""A name that is not None is read out of its Option in place: docs/examples/01-basics/03b-optional-values.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_managed_values(tmp_path: Path) -> None:
    """Lists, records, protocol values, closures, generics and fields; a borrowed read keeps no reference."""
    source = """record Point:
    name: string
    tags: list[string]

protocol Named:
    fn title(self) -> string

class Dog:
    name: string
    fn new(name: string):
        self.name = name
    pub fn title(self) -> string:
        return `dog {self.name}`

class Box:
    pub text: string = ''
    pub other: Option[string] = None
    fn new(text: Option[string] = None):
        if text is None:
            self.text := 'empty'
            return
        self.text := `full {text}`
        self.other := text

fn made(n: int32) -> Option[string]:
    return n > 0 ? `made {n}` : None

fn strings(x: Option[string]) -> list[string]:
    if x is None:
        return []
    let kept = x
    let items = [x, kept]
    let more: list[Option[string]] = [x, None]
    print(more)
    items.append(x)
    return items

fn lists(x: Option[list[string]]) -> int64:
    if x is not None:
        x.append(`{x.len()}`)
        for item in x:
            print(item)
        let a = x.get(0)
        print(`{a}`)
        return x.len()
    return -1

fn points(p: Option[Point]) -> string:
    assert p is not None
    let Point { name, tags } = p
    let other = Point { ...p, name: 'new' }
    return `{name} {tags} {p.tags.get(0)} {other.name}`

fn ends(start: Option[string]) -> string:
    let x = start
    if x is None:
        return 'none'
    let before = x
    x := made(before.len() > 2 ? 0 : 5)
    if x is None:
        return `{before} then none`
    x := `{x}+`
    let last = x ?? '?'
    x := None
    return `{before} {last} {x is None}`

fn nested(x: Option[Option[string]]) -> string:
    if x is None:
        return 'outer'
    if x is None:
        return 'inner'
    return `{x}{x.len()}`

fn deeper(x: Option[Option[Option[list[string]]]]) -> int64:
    return x is not None and x is not None and x is not None ? x.len() : 0

fn either[T](x: Option[T], other: T) -> T:
    if x is None:
        return other
    let items = [x]
    items.append(x)
    return items.get(1)

fn named(x: Option[Named]) -> string:
    return x is not None ? x.title() : '-'

fn called(f: Option[Callable[int32, string]]) -> string:
    if f is None:
        return 'no'
    let g = f
    return `{f(1)} {g(2)}`

fn closures(x: Option[string]) -> Callable[string]:
    if x is None:
        return lambda => 'none'
    fn inner() -> string:
        return `{x} {x ?? 'y'} {x is None}`
    return inner


fn made_all(n: Option[int32]) -> Iterator[string]:
    let text = made(3)
    if n is None or text is None:
        yield 'none'
        return
    for at in 0..n:
        yield `{at} {text}`
        yield text

fn unit(x: Option[None]) -> string:
    return x is None ? 'absent' : 'present'

fn pairs(x: Option[tuple[string, list[int32]]]) -> string:
    if x is None:
        return ''
    let (a, b) = x
    return `{a} {b}`

fn tries(x: Option[string]) -> Result[string, string]:
    try:
        if x is None:
            return Err('none')
        print(x.len())
        return Ok(x)
    finally:
        print(x is None ? 'f none' : `f {x}`)

fn main() -> Result[None, Error]:
    print(strings(made(1)))
    print(strings(None))
    print(lists([`{1}`, 'b']))
    print(lists(None))
    print(points(Point { name: `p{1}`, tags: [`t{2}`] }))
    print(ends(`a{1}`))
    print(ends(`abc{1}`))
    print(nested(made(2)))
    let hidden: Option[Option[string]] = made(0)
    print(nested(hidden))
    print(deeper([`{1}`]))
    print(either(made(4), 'z'))
    print(either(made(0), `z{1}`))
    print(either([1], [2]))
    print(named(Dog(`rex{1}`)))
    let word = `w{1}`
    print(called(lambda n: int32 -> string => `{word}{n}`))
    let one = closures(made(6))
    print(one())
    let two = closures(None)
    print(two())
    for text in made_all(2):
        print(text)
    print(unit(None))
    print(pairs((`k{1}`, [1, 2])))
    print(tries(made(7)))
    print(tries(None))
    print(Box(`b{1}`).text)
    print(Box().text)
    print(Box('q').other)
    return Ok(None)
"""
    expected = """\
[made 1, None]
[made 1, made 1, made 1]
[]
1
b
2
1
3
-1
p1 [t2] t2 new
a1 made 5+ true
abc1 then none
made 26
outer
1
made 4
z1
[1]
dog rex1
w11 w12
made 6 made 6 false
none
0 made 3
made 3
1 made 3
made 3
absent
k1 [1, 2]
6
f made 7
Ok(made 7)
f none
Err(none)
full b1
empty
q
"""
    run_with_asan(tmp_path, source, expected)


def test_effectful_and_async_code(tmp_path: Path) -> None:
    """The name is the value on both sides of a `perform` and of an `await`."""
    source = """import std.chrono.time as time

effect Ask:
    fn value(seed: int32) -> Option[string]:
        ...
    fn note(text: string) -> int32:
        ...

fn make(seed: int32) -> Option[string]:
    return seed == 0 ? None : `s{seed}`

fn early(seed: int32) -> string & {Ask}:
    let x = perform Ask.value(seed)
    if x is None:
        perform Ask.note('absent')
        return 'none'
    let size = perform Ask.note(x)
    let y = perform Ask.value(size)
    if y is not None and perform Ask.note(y) > 0:
        return `{x} {y} {x ?? 'q'}`
    return x

fn looped(seed: int32) -> string & {Ask}:
    let x = perform Ask.value(seed)
    let out = ''
    loop x is not None:
        out := `{out}{x}.`
        let n = perform Ask.note(x)
        if out.len() > 6:
            x := None
            continue
        x := perform Ask.value(n)
        if x is None:
            break
        perform Ask.note(x)
    return `{out} {x is None}`

fn tern(seed: int32) -> string & {Ask}:
    let x = perform Ask.value(seed)
    let n = x != None ? perform Ask.note(x) : -1
    let handler = lambda s: string -> string => x is None ? s : `{x}{s}`
    perform Ask.note(handler('!'))
    return `{n}`

fn cleanup(seed: int32) -> string & {Ask}:
    let x = perform Ask.value(seed)
    try:
        if x is None:
            return 'nothing'
        let n = perform Ask.note(x)
        return `{x}{n}`
    finally:
        print(x is None ? 'fin' : x)

async fn later(seed: int32) -> Option[list[string]]:
    await time.sleep(time.milliseconds(1))
    return seed == 0 ? None : [`l{seed}`]

async fn joined(seed: int32) -> string:
    let x = await later(seed)
    if x is None:
        return 'none'
    let y = await later(seed - 1)
    x.append('more')
    if y is None:
        return `{x}`
    await time.sleep(time.milliseconds(1))
    x.append(y.get(0))
    return `{x} {y.len()}`

async fn main() -> None:
    for seed in 0..3:
        for which in 0..4:
            let result: string = handle which == 0 ? early(seed) : which == 1 ? looped(seed) : which == 2 ? tern(seed) : cleanup(seed):
                effect Ask.value(seed) => resume make(seed)
                effect Ask.note(text):
                    print(`note {text}`)
                    return resume int32(len(text))
            print(result)
    for seed in 0..3:
        print(await joined(seed))
"""
    expected = """\
note absent
none
 true
note !
-1
fin
nothing
note s1
note s2
s1 s2 s1
note s1
note s2
note s2
note s2
note s2
s1.s2.s2. true
note s1
note s1!
2
note s1
s1
s12
note s2
note s2
s2 s2 s2
note s2
note s2
note s2
note s2
note s2
s2.s2.s2. true
note s2
note s2!
2
note s2
s2
s22
none
[l1, more]
[l2, more, l1] 1
"""
    run_with_asan(tmp_path, source, expected)


def test_options_inside_options_and_json(tmp_path: Path) -> None:
    """Each test takes one `Option` off, and `??` and `match` still take the name."""
    source = """from std.formats.json import Json
fn f(x: Option[Json], y: Json) -> Json:
    if x is None:
        return 'n'
    print(x is None)
    print(x ?? y)
    return x
fn g(x: Option[Option[int32]]) -> string:
    if x is None:
        return 'n'
    print(x ?? 5)
    print(x)
    return x is None ? 'inner' : 'value'
fn main() -> None:
    print(f(3, 4))
    let nothing: Json = None
    print(f(nothing, 4))
    let one: Option[int32] = None
    let two: Option[Option[int32]] = one
    print(g(two))
    print(two is None)
    let three: Option[Option[int32]] = 7
    print(g(three))
    print(h(3))
    print(h(None))
    print(u(3))
    print(u('a'))
fn h(x: Option[int32]) -> int32:
    if x is None:
        return 0
    let a = match x:
        None => 1
        9 => 1
        n: int32 => n
    let b = match x:
        n: int32 => n
        _ => 2
    return a + b
fn u(x: Option[Union[int32, string]]) -> int32:
    if x is None:
        return 0
    let a = match x:
        None => 1
        n: int32 => n
        s: string => 4
    let b = match x:
        n: int32 => n
        s: string => 4
    return a + b
"""
    expected = """\
false
3
3
n
n
true
7
7
value
6
0
6
8
"""
    run_with_asan(tmp_path, source, expected)


def test_type_parameters_and_unions_inside(tmp_path: Path) -> None:
    """A test for a member looks through each `Option` that the name was declared with."""
    source = """effect Ask:
    fn note(text: string) -> None:
        ...

fn either[T](x: Option[T], other: T) -> T:
    if x is None:
        return other
    return x

fn shown[T](x: Option[T]) -> string & {Ask}:
    if x is None:
        return 'none'
    perform Ask.note(`{x}`)
    let y = x
    return `{x} {y}`

fn deep(x: Option[Option[Union[list[string], string]]]) -> string:
    if x is None:
        return 'outer'
    if x is None:
        return 'inner'
    if x is string:
        return x
    x.append(`n{x.len()}`)
    return `{x}`

fn word(n: int32) -> Option[string]:
    return n > 0 ? `w{n}` : None

fn mix(n: int32) -> Option[Union[list[string], string]]:
    return n == 0 ? None : n == 1 ? `m{n}` : [`l{n}`]

class Node:
    pub name: string
    pub next: Option[Node] = None
    fn new(name: string):
        self.name = name
    pub fn last(self) -> Node:
        let at: Node = self
        let next = self.next
        loop next is not None:
            at := next
            next := next.next
        return at

fn swap(a0: Option[string], b0: Option[string]) -> string:
    let a = a0
    let b = b0
    if a is None or b is None:
        return '-'
    (a, b) := (b, a)
    return `{a} {b}`

fn main() -> None:
    let pair: Option[Option[string]] = word(4)
    print(either(pair, word(0)))
    print(either(word(5), 'o'))
    let o: Union[list[string], string] = `o{1}`
    print(either(mix(2), o))
    let texts: list[string] = handle [shown(word(2)), shown(word(0)), shown(mix(3)), shown(mix(1)), shown(pair)]:
        effect Ask.note(text):
            print(text)
            return resume None
    print(texts)
    for n in 0..3:
        let one: Option[Option[Union[list[string], string]]] = mix(n)
        print(deep(one))
    let node = Node(`a{1}`)
    let other = Node(`b{1}`)
    node.next := other
    other.next := Node(`c{1}`)
    print(node.last().name)
    print(swap(word(1), word(2)))
"""
    expected = """\
w4
w5
[l2]
w2
[l3]
m1
w4
[w2 w2, none, [l3] [l3], m1 m1, w4 w4]
outer
m1
[l2, n1]
c1
w2 w1
"""
    run_with_asan(tmp_path, source, expected)
