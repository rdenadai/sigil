"""Method calls that suspend in a receiver, an argument or a default, wherever an expression may hold them."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: clauses and functions call methods with effects.

PRELUDE = """effect Ask:
    fn next(k: string) -> string:
        ...
effect Out:
    fn o(k: string) -> string:
        ...
effect Two:
    fn two(a: string, b: string) -> string:
        ...
fn good(x: string) -> Result[string, string]:
    return Ok(x)
fn w(p: string) -> string & {Ask}:
    return perform Ask.next(p)
class T:
    pre: string
    fn new(pre: string):
        self.pre = pre
    fn say(self, x: string) -> string & {Two}:
        return `{self.pre}{perform Two.two(x, 's')}`
    fn get(self, p: string = perform Out.o('d')) -> string & {Two}:
        return perform Two.two(p, self.pre)
    fn pure(self, x: string) -> string:
        return `{self.pre}|{x}`
"""

PLACES = """class Box:
    t: T
    fn new(t: T):
        self.t = t
    fn both(self) -> string & {Two, Out}:
        return `{self.t.say(perform Out.o('f'))}{self.t.get()}`
fn pair(a: string, b: string) -> string:
    return `{a}{b}`
fn relay(c: bool) -> string & {Two, Out}:
    let t: T = T('1')
    let b: Box = Box(t)
    print(CALL)
    print(`<{CALL}>`)
    if CALL != '':
        print('if')
    print(c and CALL != '')
    let xs: list[string] = [CALL, 'z']
    print(xs)
    print(pair('a', CALL))
    print(perform Out.o(CALL))
    print(c ? CALL : 'n')
    print(handle w(CALL):
        effect Ask.next(k) => resume `h{k}`)
    match good(CALL):
        Ok(v) => print(v)
        _ => print('n')
    let last: string = ''
    last := CALL
    CALL
    let r: string = handle w('a'):
        effect Ask.next(k):
            print(CALL)
            let v: string = resume CALL
            return v
    print(r)
    print(handle w('a'):
        effect Ask.next(k) => resume CALL)
    print((perform Out.o('q')).len())
    return CALL
fn main() -> None:
    let n: int32 = 0
    let r: string = handle relay(true):
        effect Two.two(a, b):
            n += 1
            return resume `({a}{b})`
        effect Out.o(k):
            n += 1
            return resume `O{k}`
    print(r)
    print(n)
"""

# The call, and the value that it gives in each place.
CALLS = {
    "default": ("t.get()", "(Od1)", 2),
    "argument": ("t.say(perform Out.o('x'))", "1(Oxs)", 2),
    "constructed": ("T(perform Out.o('k')).say('y')", "Ok(ys)", 2),
    "chain": ("b.t.say(perform Out.o('x'))", "1(Oxs)", 2),
    "chain_default": ("b.t.get()", "(Od1)", 2),
    "own_field": ("b.both()", "1(Ofs)(Od1)", 4),
}

PROGRAMS = {
    "guard_resume": (
        """fn main() -> None:
    let r: string = handle w('a'):
        effect Ask.next(k):
            return match good('y1'):
                Ok(v) if (resume v).contains('1') => `[{v}]`
                _ => 'no'
    print(r)
""",
        "[y1]\n",
    ),
    "guard_perform": (
        """fn relay() -> string & {Out}:
    return handle w('a'):
        effect Ask.next(k):
            let q: string = match good('1'):
                Ok(v) if (perform Out.o(v)).contains('O') => perform Out.o(v)
                _ => 'no'
            return resume q
fn main() -> None:
    let r: string = handle relay():
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "O1\n",
    ),
    "guard_ask": (
        """fn relay(p: string) -> string & {Ask}:
    match good(p):
        Ok(v) if (perform Ask.next(v)).contains('1') => print('y')
        _ => print('n')
    return 'e'
fn main() -> None:
    let r: string = handle relay('1'):
        effect Ask.next(k) => resume k
""",
        "y\n",
    ),
    "guard_stmt_clause": (
        """fn main() -> None:
    let r: string = handle w('a'):
        effect Ask.next(k):
            let q: string = ''
            match good('1'):
                Ok(v) if (resume k).contains('a') => q := 'y'
                _ => q := 'n'
            print(q)
            return resume k
    print(r)
""",
        "y\na\n",
    ),
    "guard_two": (
        """fn relay(p: string) -> string & {Ask, Out}:
    let q: string = ''
    match good(p):
        Ok(v) if (perform Ask.next(v)).contains('z') and T(perform Out.o(v)).pure('k') == 'x' => q := 'first'
        Ok(v) if T(perform Out.o(v)).pre.contains('O1') => q := `second {perform Ask.next('a')}:{(perform Out.o(v)).replace('zz', '')}`
        _ => q := 'none'
    return q
fn main() -> None:
    let r: string = handle relay('1'):
        effect Ask.next(k) => resume k
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "second a:O1\n",
    ),
    "resume_tmpl": (
        """fn relay() -> string & {Out}:
    return handle w('a'):
        effect Ask.next(k):
            return resume `got {perform Out.o(k)}`
fn main() -> None:
    let r: string = handle relay():
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "got Oa\n",
    ),
    "resume_tmpl_short": (
        """fn relay() -> string & {Out}:
    return handle w('a'):
        effect Ask.next(k) => resume `got {perform Out.o(k)}`
fn main() -> None:
    let r: string = handle relay():
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "got Oa\n",
    ),
    "abort_tmpl": (
        """fn relay() -> string & {Out}:
    return handle w('a'):
        effect Ask.next(k):
            return abort `got {perform Out.o(k)}`
fn main() -> None:
    let r: string = handle relay():
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "got Oa\n",
    ),
    "ternary_fn_main": (
        """fn f1(x: string) -> string & {Out}:
    return `{perform Out.o(x)}-1`
fn f2(x: string) -> string & {Out}:
    return `{perform Out.o(x)}-2`
fn ap(g: Callable[string, string] & {Out}) -> string & {Out}:
    return g('x')
fn relay(a: string) -> string & {Out}:
    return ap(a == 'z' ? f1 : (perform Out.o(a)) == 'Oq' ? f2 : f1)
fn main() -> None:
    let r: string = handle relay('q'):
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "Ox-2\n",
    ),
    "handle_stmt": (
        """fn main() -> None:
    handle w('a'):
        effect Ask.next(k):
            print(`O:{k}`)
            return resume k
""",
        "O:a\n",
    ),
    "handle_stmt_fn": (
        """fn relay() -> string & {Out}:
    handle w('a'):
        effect Ask.next(k):
            print(`O:{k}`)
            return resume (perform Out.o(k))
    return perform Out.o('b')
fn main() -> None:
    let r: string = handle relay():
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "O:a\nOb\n",
    ),
    "handle_stmt_none": (
        """fn n(p: string) -> None & {Ask}:
    let q: string = perform Ask.next(p)
    print(`O:{q}`)
fn main() -> None:
    handle n('a'):
        effect Ask.next(k) => resume k
    print('end')
""",
        "O:a\nend\n",
    ),
    "handle_stmt_clause": (
        """fn proc(p: string) -> None & {Out}:
    print(perform Out.o(p))
fn work(p: string) -> string & {Ask, Out}:
    return handle w('x'):
        effect Ask.next(k):
            handle proc('a'):
                effect Out.o(k) => resume `O{k}`
            handle proc('b'):
                effect Out.o(m):
                    print('q')
                    abort None
            handle proc(perform Out.o('z')):
                effect Out.o(k) => resume `O{k}`
            return resume `{k}.`
fn main() -> None:
    let r: string = handle work('p'):
        effect Ask.next(k) => resume k
        effect Out.o(k) => resume `[{k}]`
    print(r)
""",
        "Oa\nq\nOOz\nx.\n",
    ),
    "handle_stmt_loop_if": (
        """fn proc(p: string) -> None & {Out}:
    print(perform Out.o(p))
fn work(p: bool) -> None & {Ask}:
    for i in 0..2:
        if p:
            handle proc(`{i}`):
                effect Out.o(k) => resume `{perform Ask.next('O')}{k}`
fn main() -> None:
    handle work(true):
        effect Ask.next(k) => resume k
    print('end')
""",
        "O0\nO1\nend\n",
    ),
    "none_method": (
        """class N:
    a: string
    fn new(a: string):
        self.a = a
    fn put(self, p: string = perform Out.o('d')) -> None & {Two}:
        print(`{self.a}{p}{perform Two.two(p, p)}`)
fn relay() -> string & {Two, Out}:
    let t: N = N('1')
    t.put()
    return 'x'
fn main() -> None:
    let r: string = handle relay():
        effect Two.two(a, b) => resume '2'
        effect Out.o(k) => resume `O{k}`
""",
        "1Od2\n",
    ),
    "none_method_recv": (
        """class N:
    a: string
    fn new(a: string):
        self.a = a
    fn put(self, p: string = perform Out.o('d')) -> None & {Two}:
        print(`{self.a}{p}{perform Two.two(p, p)}`)
fn relay() -> string & {Two, Out}:
    N(perform Out.o('q')).put()
    return 'x'
fn main() -> None:
    let r: string = handle relay():
        effect Two.two(a, b) => resume '2'
        effect Out.o(k) => resume `O{k}`
""",
        "OqOd2\n",
    ),
    "fn_default": (
        """fn d(p: string, q: string = perform Out.o('d')) -> string & {Two}:
    return `{p}{perform Two.two(p, q)}`
fn relay() -> string & {Two, Out}:
    return `{d('p')}`
fn main() -> None:
    let r: string = handle relay():
        effect Two.two(a, b) => resume '-O'
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "p-O\n",
    ),
    "capture_recv": (
        """fn relay() -> string & {Two, Out}:
    let q: string = 'q'
    let y: string = 'y'
    return handle w('a'):
        effect Ask.next(k):
            let v: string = T(q).say(perform Out.o('x'))
            return resume `{v}{y}`
fn main() -> None:
    let r: string = handle relay():
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "q<Ox,s>y\n",
    ),
    "capture_recv_resume": (
        """fn relay() -> string & {Two, Out}:
    return handle w('a'):
        effect Ask.next(k):
            return T(resume (perform Out.o('q'))).say(perform Out.o('x'))
fn main() -> None:
    let r: string = handle relay():
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(`{r}.`)
""",
        "Oq<Ox,s>.\n",
    ),
    "tmpl_recv": (
        """fn relay() -> string & {Two, Out}:
    return T(`[{perform Out.o('q')}]`).say('x')
fn main() -> None:
    let r: string = handle relay():
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "[Oq]<x,s>\n",
    ),
    "handle_recv": (
        """fn relay(n: int32) -> string & {Two, Out}:
    let v: string = T(handle w('q'):
        effect Ask.next(k) => resume `h{k}`).say('x')
    return v
fn main() -> None:
    let r: string = handle relay(1):
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "hq<x,s>\n",
    ),
    "order": (
        """fn lg(s: string) -> string & {Out}:
    return perform Out.o(s)
fn relay() -> string & {Two, Out}:
    let l: string = j(T(lg('r')).say(lg('a1')), lg('a2'), T('p').pure(lg('b1')), lg('b2'))
    return l
fn j(a: string, b: string, c: string, d: string) -> string:
    return `{a} {b} {c} {d}`
fn main() -> None:
    let r: string = handle relay():
        effect Two.two(a, b):
            print(`T{a}`)
            return resume `<{a},{b}>`
        effect Out.o(k):
            print(k)
            return resume k
    print(r)
""",
        "r\na1\nTa1\na2\nb1\nb2\nr<a1,s> a2 p|b1 b2\n",
    ),
    "try_recv": (
        """fn relay() -> Result[string, string] & {Two, Out}:
    return Ok(T(try good(perform Out.o('1'))).say('x'))
fn main() -> None:
    let r: Result[string, string] = handle relay():
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    match r:
        Ok(v) => print(`Ok {v}`)
        Err(e) => print(e)
""",
        "Ok O1<x,s>\n",
    ),
    "coalesce": (
        """fn two(x: string) -> string & {Two}:
    return perform Two.two(x, 'g')
fn fd(x: string = perform Out.o('d')) -> string:
    return x
fn relay(p: string) -> string & {Two, Out}:
    let t: T = T('1')
    let o: Option[string] = None
    let v: string = o ?? t.say(perform Out.o('a'))
    return v
fn main() -> None:
    let r: string = handle relay('q'):
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "1<Oa,s>\n",
    ),
    "coalesce_receiver": (
        """fn two(x: string) -> string & {Two}:
    return perform Two.two(x, 'g')
fn fd(x: string = perform Out.o('d')) -> string:
    return x
fn relay(p: string) -> string & {Two, Out}:
    let t: T = T('1')
    let o: Option[string] = None
    let v: string = o ?? T(perform Out.o('z')).get()
    return v
fn main() -> None:
    let r: string = handle relay('q'):
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "<Od,Oz>\n",
    ),
    "safe_then_default": (
        """fn two(x: string) -> string & {Two}:
    return perform Two.two(x, 'g')
fn fd(x: string = perform Out.o('d')) -> string:
    return x
fn relay(p: string) -> string & {Two, Out}:
    let t: T = T('1')
    let o: Option[T] = t
    return o?.pure('a') ?? t.get()
fn main() -> None:
    let r: string = handle relay('q'):
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "1|a\n",
    ),
    "safe_argument_then_default": (
        """fn two(x: string) -> string & {Two}:
    return perform Two.two(x, 'g')
fn fd(x: string = perform Out.o('d')) -> string:
    return x
fn relay(p: string) -> string & {Two, Out}:
    let t: T = T('1')
    let o: Option[T] = t
    return o?.pure(perform Out.o('a')) ?? t.get()
fn main() -> None:
    let r: string = handle relay('q'):
        effect Two.two(a, b) => resume `<{a},{b}>`
        effect Out.o(k) => resume `O{k}`
    print(r)
""",
        "1|Oa\n",
    ),
}


# Statements whose whole value is a field of what a method with effects returns.
FIELD_READS = """class Node:
    n: string
    fn new(n: string):
        self.n = n
    fn next(self) -> Node & {Out}:
        return Node(perform Out.o(self.n))
fn printed(t: Node) -> string & {Out}:
    print(t.next().n)
    return 'end'
fn declared(t: Node) -> string & {Out}:
    let x = t.next().n
    return x
fn returned(t: Node) -> string & {Out}:
    return t.next().n
fn chosen(t: Node) -> string & {Out}:
    if t.next().n == 'O1':
        return 'yes'
    return 'no'
fn stored(t: Node) -> string & {Out}:
    t.n := t.next().next().n
    return t.n
fn every() -> string & {Out}:
    let t: Node = Node('1')
    return `{printed(t)} {declared(t)} {returned(t)} {chosen(t)} {stored(t)}`
fn main() -> None:
    let r: string = handle every():
        effect Out.o(k) => resume `O{k}`
    print(r)
"""


@pytest.mark.parametrize("name", list(CALLS))
def test_a_method_call_suspends_in_every_place(tmp_path: Path, name: str) -> None:
    call, value, operations = CALLS[name]
    expected = (
        f"{value}\n<{value}>\nif\ntrue\n[{value}, z]\na{value}\nO{value}\n{value}\nh{value}\n{value}\n"
        f"{value}\n{value}\n{value}\n2\n{value}\n{16 * operations + 2}\n"
    )
    run_with_asan(tmp_path, PRELUDE + PLACES.replace("CALL", call), expected)


@pytest.mark.parametrize("name", list(PROGRAMS))
def test_method_calls(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, PRELUDE + source, expected)


def test_a_condition_that_performs_chooses_between_lambdas(tmp_path: Path) -> None:
    # Such a choice names no function, so no local can start with one.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn next(k: string) -> string:
        ...

fn ap(f: Callable[string, string], x: string) -> string:
    return f(x)

fn check(p: string) -> bool & {Ask}:
    return perform Ask.next(p) == 'p'

fn bound(p: string) -> string & {Ask}:
    let mark = `m{p}`
    let f: Callable[string, string] = (perform Ask.next(p)) == 'p' ? (lambda z: string -> string => `{mark}{z}`) : (lambda z: string -> string => z)
    return f(p)

fn argument(p: string) -> string & {Ask}:
    return ap(check(p) ? (lambda z: string -> string => `1{z}`) : (lambda z: string -> string => `2{z}`), 'x')

fn plain(p: string) -> string & {Ask}:
    return perform Ask.next(p)

fn main() -> None:
    print(handle bound('p'):
        effect Ask.next(k) => resume k)
    print(handle argument('p'):
        effect Ask.next(k) => resume `{k}!`)
    print(handle argument('p'):
        effect Ask.next(k):
            let a: string = resume k
            return `{a}{resume 'n'}`)
    print(handle plain('a'):
        effect Ask.next(k):
            let f: Callable[string, string] = (resume k) == 'a' ? (lambda z: string -> string => `y{z}`) : (lambda z: string -> string => z)
            return f(k))
""",
        "mpp\n2x\n1x2x\nya\n",
    )


def test_a_field_of_a_result_with_effects_is_the_whole_value(tmp_path: Path) -> None:
    run_with_asan(tmp_path, PRELUDE + FIELD_READS, "O1\nend O1 O1 yes OO1\n")
