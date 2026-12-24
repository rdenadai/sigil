"""Statements and nested expressions that suspend, each with an optional receiver that is None and one that is not."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: an expression with effects may stand wherever one without may.

PRELUDE = """effect Out:
    fn put(k: string) -> string:
        ...
class T:
    pub n: string
    fn new(n: string):
        self.n = n
    fn m(self, k: string) -> string:
        return `{self.n}{k}`
    fn v(self, k: string) -> None:
        print(`v{self.n}{k}`)
fn show(k: string) -> None:
    print(`s{k}`)
fn show2(k: string) -> None:
    print(`S{k}`)
fn say(k: string) -> string:
    print(k)
    return k
fn mk(k: string) -> string & {Out}:
    return perform Out.put(k)
fn mi() -> int32 & {Out}:
    return (perform Out.put('n')) == 'n' ? 1 : 2
fn mt(k: string) -> T & {Out}:
    return T(perform Out.put(k))
let hook: Callable[string, None] = show
"""

PROGRAMS = {
    "closures": (
        """fn f0(o: Option[T], s: string) -> None & {Out}:
    let c: Callable[string, None] = show
    c := show2
    c(perform Out.put('b'))
fn f1(o: Option[T], s: string) -> None & {Out}:
    hook := show
    hook(perform Out.put('b'))
    hook := show2
    hook(mk('c'))
fn f2(o: Option[T], s: string) -> None & {Out}:
    let c: Callable[string, None] = show
    c := show2
    c(`-{perform Out.put('b')}`)
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
    f1(o, 's')
    f2(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "b\nSb\nb\nsb\nc\nSc\nb\nS-b\n-\nb\nSb\nb\nsb\nc\nSc\nb\nS-b\n",
    ),
    "coalesce_into_an_option_or_a_wider_type": (
        """fn w(a: Option[string]) -> Option[string] & {Out}:
    return a ?? mk('p')
fn n(a: Option[int32]) -> int64 & {Out}:
    return a ?? mi()
fn f0(o: Option[T], s: string) -> None & {Out}:
    let a: Option[string] = None
    let x: Option[string] = a ?? perform Out.put('o')
    print(x ?? 'none')
    print(w(None) ?? 'none')
    print(n(None))
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "o\no\np\np\nn\n1\n-\no\no\np\np\nn\n1\n",
    ),
    "optional_statements": (
        """fn f0(o: Option[T], s: string) -> None & {Out}:
    o?.v(perform Out.put('z'))
fn f1(o: Option[T], s: string) -> None & {Out}:
    o?.m(perform Out.put('z'))
fn f2(o: Option[T], s: string) -> None & {Out}:
    o?.v(o?.m(mk('z')) ?? 'q')
fn f3(o: Option[T], s: string) -> None & {Out}:
    for i in 0..2:
        o?.v(perform Out.put('z'))
    if s == 's':
        o?.v(mk('y'))
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
    f1(o, 's')
    f2(o, 's')
    f3(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "-\nz\nvTz\nz\nz\nvTTz\nz\nvTz\nz\nvTz\ny\nvTy\n",
    ),
    "optional_method_with_effects": (
        """class Q:
    pub t: Option[T] = None
    fn eff(self, k: string) -> None & {Out}:
        print(`T{k}{perform Out.put('w')}`)
    fn one(self) -> None & {Out}:
        perform Out.put('q')
fn f0(o: Option[T], s: string) -> None & {Out}:
    let q: Option[Q] = o is None ? None : Q()
    q?.eff(perform Out.put('z'))
    q?.t?.v(perform Out.put('z'))
    let r: Q = Q()
    if o is not None:
        r.t?.v(perform Out.put('n'))
        r.t := T('q')
        r.t?.v(perform Out.put('w'))
        q?.one()
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "-\nz\nw\nTzw\nw\nvqw\nq\n",
    ),
    "chained_comparisons": (
        """fn f0(o: Option[T], s: string) -> None & {Out}:
    print((perform Out.put('a')) < (perform Out.put('b')) < (perform Out.put('c')))
    print((perform Out.put('b')) < (perform Out.put('a')) < (perform Out.put('c')))
fn f1(o: Option[T], s: string) -> None & {Out}:
    let i: int32 = 0
    loop i < 2 and mk('a') < mk('b') < mk('c'):
        print('in')
        i := i + 1
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
    f1(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "a\nb\nc\ntrue\nb\na\nfalse\na\nb\nc\nin\na\nb\nc\nin\n-\na\nb\nc\ntrue\nb\na\nfalse\na\nb\nc\nin\na\nb\nc\nin\n",
    ),
    "maps_inside_expressions": (
        """fn f0(o: Option[T], s: string) -> None & {Out}:
    print(len({'a': perform Out.put('z')}))
    print({perform Out.put('y'): perform Out.put('z')})
fn f1(o: Option[T], s: string) -> None & {Out}:
    let l: list[map[string, string]] = [{perform Out.put('y'): perform Out.put('z')}, {mk('w'): 'q'}]
    print(l)
fn f2(o: Option[T], s: string) -> None & {Out}:
    let m: map[string, string] = {}
    m := {perform Out.put('a'): perform Out.put('z')}
    print(m)
    let b: bool = false
    b := (perform Out.put('a')) < (perform Out.put('b')) < (perform Out.put('c'))
    print(b)
    b := mk('a') < mk('b') < mk('c') < mk('d')
    print(b)
    if mk('a') < 'q' and mk('b') < mk('c') < 'd':
        print('ok')
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
    f1(o, 's')
    f2(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "z\n1\ny\nz\n{y: z}\ny\nz\nw\n[{y: z}, {w: q}]\na\nz\n{a: z}\na\nb\nc\ntrue\na\nb\nc\nd\ntrue\na\nb\nc\nok\n-\nz\n1\ny\nz\n{y: z}\ny\nz\nw\n[{y: z}, {w: q}]\na\nz\n{a: z}\na\nb\nc\ntrue\na\nb\nc\nd\ntrue\na\nb\nc\nok\n",
    ),
    "chosen_receivers": (
        """fn f0(o: Option[T], s: string) -> None & {Out}:
    print((s == 'a' ? T('t') : T(perform Out.put('b'))).m(perform Out.put('z')))
fn f1(o: Option[T], s: string) -> None & {Out}:
    let t: T = T('t')
    print((s == 'a' ? t.m(perform Out.put('z')) : perform Out.put('b')).len())
    print((s == 's' ? t.m(perform Out.put('z')) : perform Out.put('b')).len())
fn f2(o: Option[T], s: string) -> None & {Out}:
    print((o ?? T(perform Out.put('a'))).m(perform Out.put('z')))
fn f3(o: Option[T], s: string) -> None & {Out}:
    print((o ?? T(perform Out.put('a'))).n)
    print((o ?? mt('b')).m('z'))
fn f4(o: Option[T], s: string) -> None & {Out}:
    let x = (o ?? T(perform Out.put('b'))).m('z')
    print(x)
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
    f1(o, 's')
    f2(o, 's')
    f3(o, 's')
    f4(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "b\nz\nbz\nb\n1\nz\n2\na\nz\naz\na\na\nb\nbz\nb\nbz\n-\nb\nz\nbz\nb\n1\nz\n2\nz\nTz\nT\nTz\nTz\n",
    ),
    "range_bounds": (
        """fn f0(o: Option[T], s: string) -> None & {Out}:
    for i in 0..(perform Out.put('ab')).len():
        print(i)
fn f1(o: Option[T], s: string) -> None & {Out}:
    for i in 0..mi():
        print(i)
fn f2(o: Option[T], s: string) -> None & {Out}:
    for i in mi()..(mi() + 1):
        print(i)
fn f3(o: Option[T], s: string) -> None & {Out}:
    for i in 0..mi():
        print(i)
        perform Out.put('x')
fn each(o: Option[T]) -> None & {Out}:
    f0(o, 's')
    f1(o, 's')
    f2(o, 's')
    f3(o, 's')
fn main() -> None:
    handle each(None):
        effect Out.put(k) => resume say(k)
    print('-')
    handle each(T('T')):
        effect Out.put(k) => resume say(k)
""",
        "ab\n0\n1\nn\n0\nn\nn\n1\nn\n0\nx\n-\nab\n0\n1\nn\n0\nn\nn\n1\nn\n0\nx\n",
    ),
    "generic_conversions": (
        """fn g[X](o: Option[X], d: X) -> Option[X] & {Out}:
    return o ?? same(d)
fn same[X](d: X) -> X & {Out}:
    perform Out.put('z')
    return d
fn main() -> None:
    let r: Option[int32] = handle g[int32](None, 1):
        effect Out.put(k) => resume say(k)
    print(r ?? 0)
""",
        "z\n1\n",
    ),
    "classes": (
        """protocol P:
    fn m(self, k: string) -> string:
        ...
class S(T):
    fn new(n: string):
        super(n)
fn a(o: Option[S]) -> P & {Out}:
    return o ?? S(perform Out.put('b'))
fn b(o: Option[S]) -> T & {Out}:
    let t: T = o ?? S(perform Out.put('b'))
    return t
fn main() -> None:
    let p: P = handle a(None):
        effect Out.put(k) => resume say(k)
    print('m' == 'q' ? '' : `m{p.m('')}`)
    let t: T = handle b(None):
        effect Out.put(k) => resume say(k)
    print(`m{t.n}`)
""",
        "b\nmb\nb\nmb\n",
    ),
    "union_and_result": (
        """fn a(o: Option[string]) -> Union[int32, string] & {Out}:
    return o ?? mk('b')
fn b(o: Option[string]) -> Result[Option[string], string] & {Out}:
    return Ok(o ?? mk('b'))
fn main() -> None:
    let u: Union[int32, string] = handle a(None):
        effect Out.put(k) => resume say(k)
    print(u)
    let r: Result[Option[string], string] = handle b(None):
        effect Out.put(k) => resume say(k)
    print(match r:
        Ok(x) => x is None
        Err(_) => true)
    let v: Union[int32, string] = handle a('z'):
        effect Out.put(k) => resume say(k)
    print(v)
    print(v)
""",
        "b\nb\nb\nfalse\nz\nz\n",
    ),
    "in_clause": (
        """effect Src:
    fn get() -> string:
        ...
fn f() -> string & {Src}:
    return perform Src.get()
fn g(o: Option[T]) -> string & {Out}:
    return handle f():
        effect Src.get():
            o?.v(mk('c'))
            for i in 0..mk('b').len():
                let m: map[string, string] = {'a': 'b'}
            return resume 'r'
fn main() -> None:
    let u: string = handle g(T('')):
        effect Out.put(k) => resume say(k) == 'c' ? 'a' : 'b'
    print(u)
""",
        "c\nva\nb\nr\n",
    ),
    "twice": (
        """effect Pick:
    fn n() -> int32:
        ...
fn f() -> int32 & {Pick}:
    let s: int32 = 0
    for i in 0..(perform Pick.n()):
        print(i)
        s += 3
    return s + (s < 3 < 9 ? 0 : 3)
fn main() -> None:
    let l: list[int32] = handle [f()]:
        effect Pick.n():
            let a: list[int32] = resume 3
            let b: list[int32] = resume 2
            return [6, 6]
    print(l)
""",
        "0\n1\n2\n0\n1\n[6, 6]\n",
    ),
    "int64_range": (
        """fn f() -> None & {Out}:
    let e: int64 = 2
    for i in 0..(mk('b') == 'b' ? e : 3):
        print(i)
fn main() -> None:
    handle f():
        effect Out.put(k) => resume say(k)
""",
        "b\n0\n1\n",
    ),
}


@pytest.mark.parametrize("name", list(PROGRAMS))
def test_statements_that_suspend(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, PRELUDE + source, expected)


def test_default_of_a_function_of_a_module(tmp_path: Path) -> None:
    (tmp_path / "lib.sl").write_text(
        """effect Out:
    fn put(k: string) -> string:
        ...
fn hidden() -> string & {Out}:
    return perform Out.put('h')
fn fd(a: string, b: string = perform Out.put('d')) -> string & {Out}:
    return `{a}{b}`
fn fh(a: string, b: string = hidden(), c: string = perform Out.put(a)) -> string & {Out}:
    return `{a}{b}{c}`
fn show(k: string) -> None:
    print(`s{k}`)
fn show2(k: string) -> None:
    print(`S{k}`)
let c: Callable[string, None] = show
fn change() -> None:
    c := show2
export Out, fd, fh, c, change
"""
    )
    run_with_asan(
        tmp_path,
        """import lib
from lib import Out, fd
fn f() -> string & {Out}:
    lib.c(perform Out.put('q'))
    let x: string = lib.fd('5')
    print(lib.fd('6'))
    print(lib.fd(perform Out.put('7')))
    print(lib.fh('8'))
    print(lib.fh(c='C', a=lib.fd('A')))
    print(fd('9'))
    lib.fd('z')
    return `{x}{lib.fd('e')}`
fn main() -> None:
    let s: string = handle f():
        effect Out.put(k):
            lib.change()
            return resume `<{k}>`
    print(s)
""",
        "s<q>\n6<d>\n<7><d>\n8<h><8>\nA<d><h>C\n9<d>\n5<d>e<d>\n",
    )
