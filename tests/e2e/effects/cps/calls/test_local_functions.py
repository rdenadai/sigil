"""Local functions declared in functions with effects."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a local function keeps its captures while its caller is suspended.

PURE = """effect Ask:
    fn next(k: string) -> string:
        ...
fn work() -> string & {Ask}:
    let pre: string = `p{1}`
    fn h(t: string) -> string:
        return `<{pre}{t}>`
    let a: string = h(perform Ask.next('a'))
    print(a)
    for i in 0..2:
        fn g(t: string) -> string:
            return `[{t}{i}]`
        print(g(perform Ask.next(`{i}`)))
    if a.contains('p'):
        fn fact(n: int32) -> int32:
            if n < 2:
                return 1
            return n * fact(n - 1)
        perform Ask.next('x')
        print(fact(5))
    return h(perform Ask.next('z'))
fn main() -> None:
    let r = handle work():
        effect Ask.next(k) => resume k
    print(r)
"""

VALUES = """effect Ask:
    fn next(k: string) -> string:
        ...
fn apply(f: Callable[string, string], x: string) -> string:
    return f(x)
fn work() -> string & {Ask}:
    let pre: string = perform Ask.next('pre')
    fn h(t: string) -> string:
        return `<{pre}{t}>`
    let q: Callable[string, string] = h
    print(q(perform Ask.next('a')))
    return apply(h, perform Ask.next('z'))
fn main() -> None:
    let r = handle work():
        effect Ask.next(k):
            resume `{k}1`
            return resume `{k}2`
    print(r)
"""

EFFECTFUL = """effect Ask:
    fn next(k: string) -> string:
        ...
fn apply(f: Callable[string, string] & {Ask}, x: string) -> string & {Ask}:
    return f(x)
fn work() -> string & {Ask}:
    let pre: string = perform Ask.next('pre')
    fn h(t: string) -> string & {Ask}:
        let u: string = perform Ask.next(`h{t}`)
        for i in 0..2:
            perform Ask.next(`{i}`)
        return `<{pre}{u}>`
    print(h('one'))
    let a: string = h(perform Ask.next('two'))
    print(a)
    return apply(h, 'three')
fn main() -> None:
    let r = handle work():
        effect Ask.next(k) => resume `{k}1`
    print(r)
"""

RECURSIVE = """effect Ask:
    fn next(k: int32) -> int32:
        ...
fn work() -> int32 & {Ask}:
    let base: int32 = 7
    fn sum(n: int32) -> int32 & {Ask}:
        if n == 0:
            return base
        let v: int32 = perform Ask.next(n)
        let rest: int32 = sum(n - 1)
        return v + rest
    return sum(4)
fn main() -> None:
    let r = handle work():
        effect Ask.next(k) => resume k * 2
    print(r)
"""

GENERIC = """effect Ask:
    fn next(k: string) -> string:
        ...
fn work() -> string & {Ask}:
    fn id[T](t: T) -> T:
        return t
    let a: string = id(perform Ask.next('a'))
    print(id(3))
    perform Ask.next('b')
    return id(a)
fn main() -> None:
    let r = handle work():
        effect Ask.next(k) => resume k
    print(r)
"""

CLEANUP = """effect Ask:
    fn next(k: string) -> string:
        ...
fn parse(t: string) -> Result[string, string]:
    return t.contains('z') ? Err(`bad {t}`) : Ok(`{t}!`)
fn work(k: string) -> Result[string, string] & {Ask}:
    let n: list[string] = ['s']
    fn add(t: string) -> int64:
        n.append(t)
        return n.len()
    try:
        fn both(t: string) -> Result[string, string]:
            return Ok(`{try parse(t)}{n.len()}`)
        print(add(perform Ask.next(k)))
        print(try both(perform Ask.next(k)))
    catch e:
        fn show(t: string) -> string:
            return `caught {t}{e}`
        print(show(perform Ask.next('c')))
    finally:
        fn done() -> string:
            return `done {n.len()}`
        print(done())
    return Ok(`{add('t')}`)
fn main() -> None:
    for k in ['a', 'z']:
        let r: Result[string, string] = handle work(k):
            effect Ask.next(k):
                resume `{k}1`
                return resume `{k}2`
        match r:
            Ok(v) => print(v)
            Err(e) => print(e)
"""

COMBINED = """effect Ask:
    fn next(k: string) -> string:
        ...
class Box:
    name: string
    fn new(name: string) -> Box:
        self.name = name
        return self
    fn run(self, k: string) -> string & {Ask}:
        fn wrap(t: string) -> string & {Ask}:
            return `{self.name}{perform Ask.next(t)}`
        return wrap(wrap(k))
fn twice[T](x: T, f: Callable[T, T]) -> T:
    return f(f(x))
fn outer[T](x: T) -> T & {Ask}:
    fn keep(y: T) -> T & {Ask}:
        perform Ask.next('keep')
        return y
    return keep(keep(x))
fn work() -> string & {Ask}:
    let fs: list[Callable[string, string]] = []
    for i in 0..3:
        fn g(t: string) -> string:
            return `{t}{i}`
        fs.append(g)
        perform Ask.next('loop')
    let s: string = 's'
    for f in fs:
        s := f(perform Ask.next(s))
    fn a(t: string) -> string:
        return `{t}{s}`
    s := 'changed'
    fn b(t: string) -> string & {Ask}:
        fn c(u: string) -> string:
            return a(`{u}c`)
        let r: string = c(perform Ask.next(t))
        return r
    print(b('b'))
    let l = lambda t: string -> string => a(`l{t}`)
    print(l(perform Ask.next('q')))
    print(twice(perform Ask.next('t'), a))
    print(outer(3))
    print(outer('gen'))
    return Box('box').run('k')
fn main() -> None:
    let r = handle work():
        effect Ask.next(k) => resume `{k}.`
    print(r)
"""

UNCAPTURED = """effect Ask:
    fn next(k: string) -> string:
        ...
fn plain() -> string & {Ask}:
    fn q() -> string & {Ask}:
        return perform Ask.next('q')
    fn n() -> None & {Ask}:
        perform Ask.next('n')
    fn u(t: string = 'def') -> string & {Ask}:
        return perform Ask.next(t)
    n()
    if q() == 'q':
        n()
    print(u())
    let c: complex = 1.0 + 2.0i
    fn z(d: complex) -> complex & {Ask}:
        perform Ask.next('z')
        return d * c
    let w: complex = z(c)
    print(w == c * c)
    return q()
fn main() -> None:
    let r: string = handle plain():
        effect Ask.next(k):
            return resume k
    print(r)
"""


# A generic function declares generic functions, with effects and without.
GENERIC_IN_GENERIC = """effect Ask:
    fn next(k: string) -> string:
        ...
fn outer[U](u: U) -> U & {Ask}:
    let mark: string = perform Ask.next('m')
    fn inner[T](v: T, n: int32) -> T & {Ask}:
        print(`{mark}{perform Ask.next('i')}{n}`)
        if n == 0:
            return v
        return inner(v, n - 1)
    fn quiet[T](v: T) -> list[T]:
        return [v, v]
    let first: U = inner(u, 1)
    let word: string = inner('w', 0)
    print(quiet(word).len() + quiet(first).len())
    return first
fn main() -> None:
    print(handle outer(5):
        effect Ask.next(k):
            fn twice[T](v: T) -> list[T]:
                return [v, v]
            return resume `{k}{twice(k).len()}`)
    print(handle outer('s'):
        effect Ask.next(k) => resume k)
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(PURE, "<p1a>\n[00]\n[11]\n120\n<p1z>\n", id="pure"),
        pytest.param(VALUES, "<pre1a1>\n<pre1a2>\n<pre2a1>\n<pre2a2>\n<pre2z2>\n", id="value"),
        pytest.param(EFFECTFUL, "<pre1hone1>\n<pre1htwo11>\n<pre1hthree1>\n", id="effects"),
        pytest.param(RECURSIVE, "27\n", id="rec"),
        pytest.param(GENERIC, "3\na\n", id="generic"),
        pytest.param(
            CLEANUP,
            "2\na1!2\ndone 2\na2!3\ndone 3\ndone 4\n5\na1!5\ndone 5\na2!6\ndone 6\ndone 7\ndone 7\n7\n2\ncaught c1bad z1\ndone 2\ncaught c2bad z1\ndone 3\ndone 4\ncaught c1bad z2\ndone 4\ncaught c2bad z2\ndone 5\ndone 6\ndone 6\n7\ncaught c1bad z1\ndone 7\ncaught c2bad z1\ndone 8\ndone 9\ncaught c1bad z2\ndone 9\ncaught c2bad z2\ndone 10\ndone 11\ndone 11\ndone 11\n11\n",
            id="infin",
        ),
        pytest.param(COMBINED, "b.cs.0.1.2\nlq.s.0.1.2\nt.s.0.1.2s.0.1.2\n3\ngen\nboxboxk..\n", id="many"),
        pytest.param(UNCAPTURED, "def\ntrue\nq\n", id="bare"),
        pytest.param(
            GENERIC_IN_GENERIC,
            "m2i21\nm2i20\nm2i20\n4\n5\nmi1\nmi0\nmi0\n4\ns\n",
            id="generic_in_generic",
        ),
    ],
)
def test_local_functions(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)
