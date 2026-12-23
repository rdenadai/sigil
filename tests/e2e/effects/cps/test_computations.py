"""The computation of a `handle`: any expression, its defaults, and the places its value goes to."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: a `handle` runs any expression with effects.

EXPRESSIONS = """effect Ask:
    fn next(k: string) -> string:
        ...
class P:
    fn quiet(self) -> string:
        return 'q'
    fn eff(self, k: string) -> string & {Ask}:
        return 'none'
fn main() -> None:
    let p: P = P()
    let a: string = handle p.quiet():
        effect Ask.next(k) => resume k
    let b: string = handle p.eff('a'):
        effect Ask.next(k) => resume k
    let c: string = handle `{p.eff('b')}{a}`:
        effect Ask.next(k) => resume k
    let d: string = handle a:
        effect Ask.next(k) => resume k
    print(`{a}{b}{c}{d}`)
    handle print(p.eff('c')):
        effect Ask.next(k) => resume k
"""

# Fields, module variables and the operands of an assignment take a value that a call performs for.
TARGETS = """effect Ask:
    fn next(k: string) -> string:
        ...
let total: int32 = 0
let label: string = 'L'
class Box:
    m: string
    n: int32
    items: list[string]
    fn new(m: string, n: int32, items: list[string]) -> Box:
        self.m = m
        self.n = n
        self.items = items
        return self
fn inner(b: Box) -> string & {Ask}:
    b.n += 1
    return `{b.m}{perform Ask.next('in')}`
fn num(b: Box) -> int32 & {Ask}:
    perform Ask.next('num')
    return b.n
fn echo(k: string) -> string & {Ask}:
    return `<{k}>`
fn work(k: string) -> string & {Ask}:
    let b: Box = Box('m', 1, ['i'])
    b.m := inner(b)
    print(b.m)
    b.n += num(b)
    b.n := b.n + num(b)
    print(b.n)
    b.items := [inner(b), k]
    print(b.items)
    total := total + num(b)
    total += 1
    label := perform Ask.next(label)
    label := inner(b)
    print(`{total} {label}`)
    return perform Ask.next(k)
fn main() -> None:
    let on: bool = true
    let last: string = ''
    let r: string = handle work('k'):
        effect Ask.next(k):
            for i in 0..2:
                let unused: string = `{k}{i}`
            if on and k == 'k':
                for i in 0..2:
                    let got: string = resume `{k}{i}`
                    last := `{last}{got}`
            return resume `{k}.`
    print(`{r} {last}`)
    let s: string = handle echo(perform Ask.next('p')):
        effect Ask.next(k) => resume `{k}!`
    print(s)
"""

# The default of a method performs when a call leaves the argument out, also as an operand.
DEFAULTS = """effect Choice:
    fn pick() -> int32:
        ...

class Worker:
    fn read(self, first: int32 = 2, value: int32 = first + perform Choice.pick()) -> int32 & {Choice}:
        return value + perform Choice.pick()
    fn pure(self, first: int32 = 2, value: int32 = first + perform Choice.pick()) -> int32:
        return value

fn go(w: Worker) -> int32 & {Choice}:
    let a: int32 = w.read(first=5)
    return a + w.read() + w.pure() + w.pure(first=3)

fn main() -> None:
    let w: Worker = Worker()
    let result: int32 = handle go(w):
        effect Choice.pick() => resume 7
    print(result)
    print(handle w.read(first=5):
        effect Choice.pick() => resume 7)
"""

PROTOCOL_PARAMETER = """effect Ask:
    fn next(k: string) -> string:
        ...
class P:
    fn eff(self, k: string) -> string & {Ask}:
        return perform Ask.next(k)
protocol Q:
    fn eff(self, k: string) -> string & {Ask}:
        ...
fn viaq(q: Q) -> string & {Ask}:
    return q.eff('x')
fn main() -> None:
    let b: string = handle viaq(P()):
        effect Ask.next(k) => resume k
    print(b)
"""

FALLBACKS = """effect Ask:
    fn next(k: string) -> string:
        ...
    fn opt(k: string) -> Option[string]:
        ...
    fn num(k: int32) -> int32:
        ...
fn parse(t: string) -> Result[string, string]:
    return t.contains('z') ? Err(`bad {t}`) : Ok(`{t}!`)
fn find(k: string) -> Option[string]:
    if k.contains('z'):
        return None
    return k
fn work(k: string) -> Result[string, string] & {Ask}:
    let a: string = (perform Ask.opt(k)) ?? `a{perform Ask.next(k)}{perform Ask.num(3)}`
    print(a)
    let b: string = find(k) ?? (perform Ask.next(try parse(perform Ask.next('b'))))
    print(b)
    b := find(k) ?? `b{b}{try parse(perform Ask.next('c'))}`
    print(b)
    print(find(k) ?? `c{perform Ask.next(k)}`)
    if (find(k) ?? `{perform Ask.next(k)}`) == 'z1':
        print('yes')
    return Ok(find(k) ?? `d{perform Ask.next(perform Ask.next(k))}`)
fn main() -> None:
    for k in ['a', 'z']:
        let r: Result[string, string] = handle work(k):
            effect Ask.next(k):
                print(`next {k}`)
                return resume `{k}1`
            effect Ask.num(k) => resume k
            effect Ask.opt(k):
                let f: Option[string] = find(k)
                return resume f
        match r:
            Ok(v) => print(v)
            Err(e) => print(e)
"""
FALLBACKS_OUTPUT = (
    "a\na\na\na\na\n"
    "next z\naz13\n"
    "next b\nnext b1!\nb1!1\n"
    "next c\nbb1!1c1!\n"
    "next z\ncz1\n"
    "next z\nyes\n"
    "next z\nnext z1\ndz11\n"
)

# A loop body is a function of its own, so it needs its own copy of a complex local.
COMPLEX_LOCALS = """effect Choice:
    fn point() -> complex:
        ...
fn work() -> int32 & {Choice}:
    let saved: complex = complex(1.0, 2.0)
    for i in 1..3:
        let y: complex = perform Choice.point()
        print(y)
    for i in [1, 2]:
        let y: complex = perform Choice.point()
        print(y)
    for i in 'ab':
        let y: complex = perform Choice.point()
        print(y)
    let n: int32 = 0
    loop n < 2:
        n += 1
        let y: complex = perform Choice.point()
        print(y)
    print(saved)
    return 1
fn main() -> None:
    let result: int32 = handle work():
        effect Choice.point():
            return resume complex(3.0, 4.0)
    print(result)
"""

# The staged call releases the copy that it made of its complex argument.
COMPLEX_ARGUMENT = """effect Choice:
    fn pick() -> int32:
        ...
fn make() -> complex:
    return complex(1.0, 2.0)
fn choose(value: complex) -> int32 & {Choice}:
    let number = perform Choice.pick()
    print(value)
    return number
fn outer() -> int32 & {Choice}:
    let a: int32 = choose(make())
    choose(make())
    return choose(make()) + a
fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.pick() => resume 1
    print(result)
"""

# A computation without a value gives an absent option.
ABSENT = """effect Choice:
    fn pick() -> None:
        ...
fn quiet() -> None & {Choice}:
    perform Choice.pick()
fn main() -> None:
    let a: Option[string] = handle quiet():
        effect Choice.pick() => abort None
    let absent: Option[string] = None
    print(a == absent)
    let b: Option[int32] = 3
    b := handle perform Choice.pick():
        effect Choice.pick() => resume None
    let missing: Option[int32] = None
    print(b == missing)
"""

# A guard of several operations is bound again for its emission, after the check has bound it.
GUARDS = """effect Ask:
    fn next(k: int32) -> bool:
        ...
fn choose(n: int32) -> string & {Ask}:
    match n:
        1 if perform Ask.next(1) and (perform Ask.next(2) or (perform Ask.next(3))) => print('one')
        _ => print('other')
    return (perform Ask.next(4)) ? 'yes' : 'no'
fn route(n: int32) -> string & {Ask}:
    return handle choose(n):
        effect Ask.next(k):
            match n:
                1 if perform Ask.next(k + 10) and (perform Ask.next(k + 20) and (perform Ask.next(k + 30))) => print(k)
                _ => print('skipped')
            return resume k != 2
fn main() -> None:
    for n in 1..3:
        let result: string = handle route(n):
            effect Ask.next(k):
                print(`asked {k}`)
                return resume k != 24
        print(result)
"""
GUARDS_OUTPUT = (
    "".join(f"asked {k + 10}\nasked {k + 20}\nasked {k + 30}\n{k}\n" for k in (1, 2, 3))
    + "one\nasked 14\nasked 24\nskipped\nyes\nother\nskipped\nyes\n"
)

# A generic function handles another one, whose `finally` uses its own type parameter.
GENERIC_CLEANUP = """effect Ask:
    fn ask() -> int32:
        ...
fn body[T](v: T) -> int32 & {Ask}:
    try:
        return perform Ask.ask()
    finally:
        print(v)
fn run[Q](q: Q) -> int32:
    let r: int32 = handle body(q):
        effect Ask.ask():
            print(q)
            return resume 5
    return r
fn main() -> None:
    print(run(1))
    print(run('s'))
"""

# The left side of `??` and the call in an arm have operands of their own that perform.
OPERANDS = """effect Ask:
    fn next(k: string) -> string:
        ...
fn parse(t: string) -> Result[string, string]:
    return Err(t)
fn find(k: string) -> Option[string]:
    return k
fn note(k: string) -> None:
    print(`note {k}`)
fn work() -> Result[string, string] & {Ask}:
    let v: string = find(`c{perform Ask.next('b')}`) ?? 'a'
    v := find(`{v}{perform Ask.next('d')}`) ?? `e{perform Ask.next('f')}`
    print(v)
    try:
        print(try parse(v))
    catch e:
        match parse(e):
            Err(c) => note(`{c}{perform Ask.next('g')}`)
            Ok(c) => v := c
    return Ok(find(`{v}{perform Ask.next('h')}`) ?? 'a')
fn main() -> None:
    let r: Result[string, string] = handle work():
        effect Ask.next(k) => resume `{k}.`
    match r:
        Ok(v) => print(v)
        Err(e) => print(e)
"""


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        pytest.param(EXPRESSIONS, "qnonenoneqq\nnone\n", id="expressions"),
        pytest.param(TARGETS, "min.\n8\n[min.in., k]\n10 min.in.\nk. k0k1\n<p!>\n", id="targets"),
        pytest.param(DEFAULTS, "54\n19\n", id="defaults"),
        pytest.param(PROTOCOL_PARAMETER, "x\n", id="protocol_parameter"),
        pytest.param(FALLBACKS, FALLBACKS_OUTPUT, id="fallbacks"),
        pytest.param(COMPLEX_LOCALS, "3+4i\n" * 8 + "1+2i\n1\n", id="complex_locals"),
        pytest.param(COMPLEX_ARGUMENT, "1+2i\n1+2i\n1+2i\n2\n", id="complex_argument"),
        pytest.param(ABSENT, "true\ntrue\n", id="absent"),
        pytest.param(GUARDS, GUARDS_OUTPUT, id="guards"),
        pytest.param(GENERIC_CLEANUP, "1\n1\n1\n5\ns\ns\ns\n5\n", id="generic_cleanup"),
        pytest.param(OPERANDS, "cb.d.\nnote cb.d.g.\ncb.d.h.\n", id="operands"),
    ],
)
def test_effectful_expressions(tmp_path: Path, program: str, expected: str) -> None:
    run_with_asan(tmp_path, program, expected)
