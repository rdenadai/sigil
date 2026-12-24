"""Forms of calls and values that suspend: named arguments, defaults, templates, lambdas and optional calls."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: an expression with effects may stand wherever one without may.

EFFECTS = """effect Out:
    fn o(k: string) -> string:
        ...
"""
OBJECTS = """protocol Speaks:
    fn speak(self, k: string) -> string:
        ...
class T:
    pub n: string
    fn new(n: string):
        self.n = n
    fn d(self, a: string, p: string = 'z') -> string:
        return `{self.n}{a}{p}`
    fn m(self, k: string) -> string & {Out}:
        return `{self.n}{perform Out.o(k)}`
    fn e(self, a: string, p: string = perform Out.o('D')) -> string & {Out}:
        return `{self.n}{a}{p}{perform Out.o('!')}`
    fn speak(self, k: string) -> string:
        return `{self.n}{k}`
class U:
    pub t: T
    pub o: Option[T] = None
    fn new(t: T):
        self.t = t
class W:
    pub u: U
    fn new(u: U):
        self.u = u
fn side(k: string) -> string:
    print(k)
    return k
fn list_of(a: string, b: list[string]) -> list[string]:
    return b
fn join(a: string, b: string) -> string:
    return `{a}{b}`
"""
DEFAULTS = """fn j(a: string, b: string = perform Out.o('D')) -> string & {Out}:
    return `{a}{b}`
fn k(a: string, b: string = perform Out.o(a)) -> string:
    return `{a}{b}`
fn join(a: string, b: string) -> string:
    return `{a}{b}`
"""
LAMBDAS = """fn n1(s: string) -> string:
    return `n{s}`
fn ap(f: Callable[string, string], k: string) -> string:
    return f(k)
fn join(a: string, b: string) -> string:
    return `{a}{b}`
class H:
    pub f: Callable[string, string] = n1
fn two(k: string) -> Result[string, string] & {Out}:
    return Ok(perform Out.o(k))
"""

PROGRAMS = {
    "named_arguments_of_a_field": (
        OBJECTS,
        """fn f(u: U) -> string & {Out}:
    return u.t.d(p=perform Out.o('2'), a=perform Out.o('1'))
fn main() -> None:
    let s: string = handle f(U(T('T'))):
        effect Out.o(k) => resume k
    print(s)
""",
        "T12\n",
    ),
    "named_arguments_of_a_chain": (
        OBJECTS,
        """fn f(w: W) -> string & {Out}:
    w.u.t.e(p=perform Out.o('2'), a='1')
    return `{w.u.t.e(a='1')}{w.u.t.e(p=perform Out.o('2'), a='1')}{w.u.t.e(a=perform Out.o('1'))}`
fn main() -> None:
    let s: string = handle f(W(U(T('T')))):
        effect Out.o(k) => resume k
    print(s)
""",
        "T1D!T12!T1D!\n",
    ),
    "named_argument_in_a_named_argument": (
        OBJECTS,
        """fn main() -> None:
    let u = U(T('T'))
    handle u.t.d(p=perform Out.o('2'), a='1'):
        effect Out.o(k) => resume k
    let s: string = handle join(b=u.t.d(a=perform Out.o('1')), a=u.t.d(p=perform Out.o('2'), a='1')):
        effect Out.o(k) => resume k
    print(s)
""",
        "T12T1z\n",
    ),
    "template_as_a_named_argument": (
        OBJECTS,
        """fn f() -> string & {Out}:
    let r = join(a='a', b=`{perform Out.o('b')}`)
    return join(b=join(b=`{perform Out.o('b')}`, a=' 1'), a=r)
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "ab 1b\n",
    ),
    "template_in_the_list_of_a_loop": (
        OBJECTS,
        """fn f() -> None & {Out}:
    for x in [`<{perform Out.o('a')}>`, `<{perform Out.o('b')}>`]:
        print(x)
    for x in [perform Out.o('x')]:
        print(x)
    for x in list_of(`{perform Out.o('')}`, [`{perform Out.o('')}`]):
        print(x)
fn main() -> None:
    handle f():
        effect Out.o(k) => resume k
""",
        "<a>\n<b>\nx\n\n",
    ),
    "default_that_reads_a_template": (
        OBJECTS,
        """fn j(a: string, b: string = a) -> string:
    return `{a}{b}`
fn f() -> string & {Out}:
    return j(`a{perform Out.o('b')}`)
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(`{s} x`)
""",
        "abab x\n",
    ),
    "default_after_a_template": (
        OBJECTS,
        """fn j(a: string, b: string = perform Out.o('D')) -> string & {Out}:
    return `{a}{b}`
fn f() -> string & {Out}:
    return j(`a{perform Out.o('b')}`)
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "abD\n",
    ),
    "handle_as_a_named_argument": (
        OBJECTS,
        """fn main() -> None:
    let s: string = join(b=(handle perform Out.o('q'):
        effect Out.o(k) => resume k), a='x')
    print(s)
""",
        "xq\n",
    ),
    "two_optional_calls": (
        OBJECTS,
        """fn f(n: Option[T], t: Option[T]) -> string & {Out}:
    return n?.m('3') ?? t?.m('4') ?? 'x'
fn main() -> None:
    let s: string = handle `{f(T('N'), T('T'))} {f(None, T('T')).replace('4', '3')} {f(None, None)}`:
        effect Out.o(k) => resume k
    print(s)
""",
        "N3 T3 x\n",
    ),
    "four_optional_values": (
        OBJECTS,
        """fn f(n: Option[T], t: Option[T], k: Option[T]) -> string & {Out}:
    return `{n?.m(perform Out.o('3')) ?? t?.speak(perform Out.o('4')) ?? k?.m('5') ?? perform Out.o('x')}`
fn main() -> None:
    let s: string = handle `{f(T('N'), T('T'), None)} {f(None, T('T'), None)} {f(None, None, T('K'))} {f(None, None, None)}`:
        effect Out.o(k) => resume k
    print(s)
""",
        "N3 T4 K5 x\n",
    ),
    "nested_choice_of_lambdas": (
        OBJECTS,
        """fn f(a: bool) -> string & {Out}:
    let h: Callable[string, string] = a ? (lambda s: string => `a{s}`) : ((perform Out.o('y')) == 'y' ? (lambda s: string => `b{s}`) : (lambda s: string => `c{s}`))
    return h('1')
fn main() -> None:
    let s: string = handle f(false):
        effect Out.o(k) => resume k
    print(s)
""",
        "b1\n",
    ),
    "returned_choice_that_performs": (
        OBJECTS,
        """fn f(a: bool) -> Callable[string, string] & {Out}:
    return a ? (lambda s: string => `a{s}`) : ((perform Out.o('y')) == 'y' ? (lambda s: string => `b{s}`) : (lambda s: string => `c{s}`))
fn main() -> None:
    let h: Callable[string, string] = handle f(false):
        effect Out.o(k) => resume k
    print(h('1'))
""",
        "b1\n",
    ),
    "returned_choice": (
        OBJECTS,
        """fn f(a: bool) -> Callable[string, string] & {Out}:
    perform Out.o('')
    return a ? (lambda s: string => `a{s}`) : (lambda s: string => `b{s}`)
fn main() -> None:
    let h: Callable[string, string] = handle f(false):
        effect Out.o(k) => resume k
    print(h('1'))
""",
        "b1\n",
    ),
    "returned_lambda_or_function": (
        OBJECTS,
        """fn n(s: string) -> string:
    return `b{s}`
fn f(a: bool) -> Callable[string, string] & {Out}:
    perform Out.o('')
    return a ? (lambda s: string => `a{s}`) : n
fn main() -> None:
    let h: Callable[string, string] = handle f(false):
        effect Out.o(k) => resume k
    print(h('1'))
""",
        "b1\n",
    ),
    "bound_method_in_a_generic_function": (
        OBJECTS,
        """fn g[S: Speaks](s: S, x: string) -> string & {Out}:
    let r = s.speak(perform Out.o(x))
    return `{r} {s.speak(perform Out.o(x))}`
fn main() -> None:
    let s: string = handle g(T('T'), 'x'):
        effect Out.o(k) => resume k
    print(s)
""",
        "Tx Tx\n",
    ),
    "protocol_value_in_a_generic_function": (
        OBJECTS,
        """fn g[X](p: Speaks, v: X) -> string & {Out}:
    p.speak(perform Out.o('q'))
    return `{p.speak(perform Out.o('x'))} {join(p.speak(k=perform Out.o('x')), '')}`
fn main() -> None:
    let s: string = handle g(T('T'), 4):
        effect Out.o(k) => resume k
    print(s)
""",
        "Tx Tx\n",
    ),
    "object_as_a_protocol": (
        OBJECTS,
        """fn mk(a: string) -> Speaks & {Out}:
    return T(perform Out.o(a))
fn mk2(a: string) -> Speaks & {Out}:
    let t: Speaks = T(n=perform Out.o(a))
    return t
fn main() -> None:
    let a: Speaks = handle mk('x'):
        effect Out.o(k) => resume k
    let b: Speaks = handle mk2('y'):
        effect Out.o(k) => resume k
    print(`{a.speak('1')} {b.speak('1')}`)
""",
        "x1 y1\n",
    ),
    "object_of_two_operations": (
        OBJECTS,
        """class P:
    n: string
    m: string
    fn new(n: string, m: string):
        self.n = n
        self.m = m
    fn speak(self, k: string) -> string:
        return `{self.n}{self.m}{k}`
fn mk(a: string) -> Speaks & {Out}:
    return P(perform Out.o(a), m=perform Out.o('y'))
fn main() -> None:
    let a: Speaks = handle mk('x'):
        effect Out.o(k) => resume k
    print(a.speak('1'))
""",
        "xy1\n",
    ),
    "default_that_performs_with_the_argument": (
        DEFAULTS,
        """fn f() -> string & {Out}:
    let x = k(perform Out.o('b'))
    return x
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "bb\n",
    ),
    "default_that_performs_in_an_argument": (
        DEFAULTS,
        """fn f() -> string & {Out}:
    return join('<', join(j(a=perform Out.o('b')), '>'))
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "<bD>\n",
    ),
    "default_that_performs_in_a_generic_function": (
        DEFAULTS,
        """fn g[T](v: T, a: string, b: string = perform Out.o(a)) -> string & {Out}:
    return `{a}{v}{b}`
fn main() -> None:
    let s: string = handle g(4, perform Out.o('b')):
        effect Out.o(k) => resume k
    print(s)
""",
        "b4b\n",
    ),
    "default_after_named_arguments": (
        DEFAULTS,
        """fn say(k: string) -> string:
    print(k)
    return k
fn g(a: string, b: string, c: string = perform Out.o('3')) -> string:
    return `{a}{b}{c}`
fn f() -> string & {Out}:
    return `r{g(b=perform Out.o('1'), a=say('2'))}`
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k):
            print(k)
            return resume k
    print(s.replace('r213', 'r123'))
""",
        "1\n2\n3\nr123\n",
    ),
    "default_in_a_condition": (
        DEFAULTS,
        """fn f(c: bool) -> string & {Out}:
    let t: string = ''
    for i in 0..2:
        t := c and j(perform Out.o('b')) == 'bD' ? j(`{perform Out.o('b')}`) : 'no'
    return t
fn main() -> None:
    let s: string = handle f(true):
        effect Out.o(k) => resume k
    print(s)
""",
        "bD\n",
    ),
    "default_of_a_constructor": (
        DEFAULTS,
        """class Q:
    pub v: string
    fn new(v: string, b: string = perform Out.o(v)):
        self.v = `{v}{b}`
fn f() -> string & {Out}:
    return `{Q(perform Out.o('b')).v}!`
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "bb!\n",
    ),
    "default_after_a_spread": (
        DEFAULTS,
        """fn t() -> tuple[string, string] & {Out}:
    return (perform Out.o('a'), 'b')
fn g(a: string, b: string, c: string = perform Out.o('1')) -> string:
    return `{a}{b}{c}`
fn f() -> string & {Out}:
    return g(...t())
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "ab1\n",
    ),
    "default_with_numbers": (
        DEFAULTS,
        """fn g(a: int32, b: int32 = perform N2.n(3)) -> int32:
    return a + b
effect N2:
    fn n(k: int32) -> int32:
        ...
fn f() -> int64 & {N2}:
    return g(perform N2.n(4))
fn main() -> None:
    let s: int64 = handle f():
        effect N2.n(k) => resume k
    print(s)
""",
        "7\n",
    ),
    "lambda_in_a_field": (
        LAMBDAS,
        """fn f(a: bool) -> string & {Out}:
    let h = H()
    let z = 'b'
    h.f := (perform Out.o('y')) == 'y' ? (lambda s: string => `{z}{s}`) : (lambda s: string => `c{s}`)
    let g = h.f
    let v: Callable[string, string] = n1
    v := a ? (lambda s: string => `a{s}`) : ((perform Out.o('y')) == 'y' ? (lambda s: string => `{z}{s}`) : n1)
    return `{g('1')} {v('1')}`
fn main() -> None:
    let s: string = handle f(false):
        effect Out.o(k) => resume k
    print(s)
""",
        "b1 b1\n",
    ),
    "lambda_from_a_clause": (
        LAMBDAS,
        """fn main() -> None:
    let s: Callable[string, string] = handle n2(perform Out.o('b')):
        effect Out.o(k):
            if k == 'b':
                return lambda s: string => `{k}{s}`
            return resume k
    print(s('1'))
fn n2(s: string) -> Callable[string, string]:
    return n1
""",
        "b1\n",
    ),
    "lambda_from_a_match": (
        LAMBDAS,
        """fn f(a: int32) -> Callable[string, string] & {Out}:
    let z = perform Out.o('b')
    return match a:
        1 => lambda s: string => `a{s}`
        _ => lambda s: string => `{z}{s}`
fn main() -> None:
    let s: Callable[string, string] = handle f(2):
        effect Out.o(k) => resume k
    print(s('1'))
""",
        "b1\n",
    ),
    "templates_in_a_set": (
        LAMBDAS,
        """fn f() -> string & {Out}:
    let r = ''
    for x in {`{perform Out.o('a')}`, 'a'}:
        r := `{r}{x}1 `
    for x in [join('b', `{perform Out.o('2')}`)]:
        r := `{r}{x}`
    return r
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "a1 b2\n",
    ),
    "try_in_the_list_of_a_loop": (
        LAMBDAS,
        """fn f() -> Result[string, string] & {Out}:
    let r = ''
    for x in [try two('a'), `{try two('b')}`]:
        r := `{r}{x}`
    return Ok(r)
fn main() -> None:
    let s: Result[string, string] = handle f():
        effect Out.o(k) => resume k
    print(match s:
        Ok(v) => v
        Err(e) => 'bad')
""",
        "ab\n",
    ),
    "templates_in_a_map": (
        LAMBDAS,
        """fn f() -> string & {Out}:
    let m = {`{perform Out.o('a')}`: `{perform Out.o('b')}`}
    return `{m}`
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "{a: b}\n",
    ),
    "templates_around_an_optional_call": (
        LAMBDAS,
        """fn f(a: Option[string]) -> string & {Out}:
    return a?.replace('x', `{perform Out.o('b')}`) ?? join(a='z', b=`{perform Out.o('q')}`)
fn main() -> None:
    let s: string = handle f(None):
        effect Out.o(k) => resume k
    print(s)
""",
        "zq\n",
    ),
    "nested_operation_in_an_optional_call": (
        LAMBDAS,
        """fn f(a: Option[string]) -> Option[string] & {Out}:
    return a?.replace(perform Out.o(perform Out.o('x')), join('', `{perform Out.o('b')}`))
fn main() -> None:
    let s: Option[string] = handle f('ax'):
        effect Out.o(k) => resume k
    print(s ?? 'n')
""",
        "ab\n",
    ),
    "optional_call_that_gives_an_option": (
        LAMBDAS,
        """class V:
    pub v: string
    fn new(v: string):
        self.v = v
    fn get(self, k: string) -> Option[string] & {Out}:
        return (perform Out.o(k)) == self.v ? k : None
fn f(a: Option[V]) -> string & {Out}:
    return `{a?.get('b') ?? perform Out.o('z')}{a?.get('c') ?? join('', perform Out.o('q'))}`
fn main() -> None:
    let s: string = handle f(V('b')):
        effect Out.o(k) => resume k
    print(s)
""",
        "bq\n",
    ),
    "optional_calls_beside_an_operation": (
        OBJECTS,
        """fn f(u: U, s: string) -> string & {Out}:
    print(u.o?.d(perform Out.o('a')) ?? (u.o?.d('b') ?? 'c'))
    print(u.o?.d('a') ?? u.o?.d(perform Out.o('b')) ?? side('c'))
    print(u.o?.d(s == 's' ? perform Out.o('a') : 'b') ?? 'c')
    let v: Option[string] = u.o?.d('a')
    return v ?? `{(s == 's' ? perform Out.o('q') : 'x')}`
fn main() -> None:
    let u: U = U(T('T'))
    let s: string = handle f(u, 's'):
        effect Out.o(k) => resume side(k)
    print(s)
    u.o := T('O')
    let t: string = handle f(u, 's'):
        effect Out.o(k) => resume side(k)
    print(t)
""",
        "c\nc\nc\nc\nq\nq\na\nOaz\nOaz\na\nOaz\nOaz\n",
    ),
    "default_that_performs_around_a_method_with_an_operation": (
        OBJECTS + DEFAULTS.split("fn k(")[0],
        """fn f(t: T) -> string & {Out}:
    return j(t.d(perform Out.o('1'), t.n))
fn main() -> None:
    let s: string = handle f(T('T')):
        effect Out.o(k) => resume side(k)
    print(s)
""",
        "1\nD\nT1TD\n",
    ),
    "method_result_after_a_call_that_suspends": (
        OBJECTS,
        """let G: T = T('G')
fn f() -> string & {Out}:
    return join(G.e('1'), G.speak('2'))
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k):
            G := T('N')
            return resume k
    print(s)
""",
        "G1D!N2\n",
    ),
    "optional_call_of_a_method_with_a_conditional": (
        OBJECTS,
        """fn f(u: U, t: T, s: string) -> string & {Out}:
    print(u.o?.d(t.m(u.o?.m('1') ?? s)) ?? 'c')
    return u.o?.d(t.m(s == 's' ? perform Out.o('2') : s)) ?? 'c'
fn main() -> None:
    let u: U = U(T('T'))
    let s: string = handle f(u, u.t, 's'):
        effect Out.o(k) => resume side(k)
    print(s)
    u.o := T('O')
    let t: string = handle f(u, u.t, 's'):
        effect Out.o(k) => resume side(k)
    print(t)
""",
        "c\nc\n1\nO1\nOTO1z\n2\n2\nOT2z\n",
    ),
    "closure_in_a_list_is_read_before_its_argument": (
        LAMBDAS,
        """let call: Callable[string, string] = n1
class V:
    fn get(self, k: string) -> string & {Out}:
        return perform Out.o(k)
fn f(v: V) -> string & {Out}:
    return `{[call(v.get('a')), call('b')]}`
fn main() -> None:
    let s: string = handle f(V()):
        effect Out.o(k):
            call := lambda x: string => `N{x}`
            return resume k
    print(s)
""",
        "[na, Nb]\n",
    ),
    "tuple_of_a_template_and_an_operation": (
        OBJECTS,
        """fn f(u: U) -> string & {Out}:
    let (a, b) = (`{(u.o?.d(perform Out.o('1')) ?? (u.o?.d('2') ?? '3'))}-`, perform Out.o('4'))
    (a, b) := (b, `{perform Out.o(a)}`)
    return join(a, b)
fn main() -> None:
    let s: string = handle f(U(T('T'))):
        effect Out.o(k) => resume side(k)
    print(s)
""",
        "4\n3-\n43-\n",
    ),
    "target_of_an_assignment_is_read_before_a_template": (
        OBJECTS,
        """let G: T = T('G')
fn f(t: T) -> string & {Out}:
    G.n := `{perform Out.o('1')}-{G.n}`
    return t.n
fn main() -> None:
    let s: string = handle f(G):
        effect Out.o(k):
            G := T('N')
            return resume k
    print(`{s} {G.n}`)
""",
        "1-N N\n",
    ),
}


@pytest.mark.parametrize("name", list(PROGRAMS))
def test_forms_that_suspend(tmp_path: Path, name: str) -> None:
    declarations, source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, EFFECTS + declarations + source, expected)
