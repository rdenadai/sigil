"""Calls with effects in a handler clause: their operations, and the statements that use their values."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: a clause calls functions with effects.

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
fn w0(p: string) -> string & {Two}:
    return perform Two.two(p, 'second')
fn w1(p: string) -> Result[string, string] & {Out}:
    return Ok(perform Out.o(p))
fn w2(p: string) -> string & {Out}:
    return perform Out.o(p)
"""

PROGRAMS = {
    "relay_resume": (
        """fn relay(p: string) -> string & {Two}:
    return handle w2(p):
        effect Out.o(k):
            return w0(resume k)
fn main() -> None:
    print(handle relay('p'):
        effect Two.two(a, b) => resume `{a}-{b}`)
""",
        "p-second\n",
    ),
    "relay_perform": (
        """fn relay(p: string) -> string & {Two, Ask}:
    return handle w2(p):
        effect Out.o(k):
            return resume w0(perform Ask.next(k))
fn main() -> None:
    let r: string = handle relay('p'):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Ask.next(k) => resume `{k}!`
    print(r)
""",
        "p!-second\n",
    ),
    "method": (
        """class T:
    fn w0(self, p: string) -> string & {Two}:
        return perform Two.two(p, 'm')
fn relay(p: string) -> string & {Two, Ask}:
    let t: T = T()
    return handle w2(p):
        effect Out.o(k):
            return t.w0(perform Ask.next(resume k))
fn main() -> None:
    let r: string = handle relay('p'):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Ask.next(k) => resume `{k}!`
    print(r)
""",
        "p!-m\n",
    ),
    "constructor": (
        """class C:
    v: string
    fn new(v: string) & {Two}:
        self.v = perform Two.two(v, 'c')
fn relay(p: string) -> string & {Two, Out}:
    return handle w(p):
        effect Ask.next(k):
            let c: C = C(perform Out.o(resume k))
            return c.v
fn main() -> None:
    let r: string = handle relay('p'):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Out.o(k) => resume `{k}!`
    print(r)
""",
        "p!-c\n",
    ),
    "callable": (
        """fn relay(p: string, f: Callable[string, string] & {Two}) -> string & {Two, Out}:
    return handle w(p):
        effect Ask.next(k):
            return f(perform Out.o(resume k))
fn main() -> None:
    let r: string = handle relay('p', w0):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Out.o(k) => resume `{k}!`
    print(r)
""",
        "p!-second\n",
    ),
    "protocol": (
        """protocol Named:
    fn m(self, p: string) -> string & {Two}:
        ...
class T:
    fn m(self, p: string) -> string & {Two}:
        return perform Two.two(p, 'x')
fn relay(p: string, t: Named) -> string & {Two, Out}:
    return handle w(p):
        effect Ask.next(k):
            return t.m(perform Out.o(resume k))
fn main() -> None:
    let r: string = handle relay('p', T()):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Out.o(k) => resume `{k}!`
    print(r)
""",
        "p!-x\n",
    ),
    "super": (
        """class B:
    fn m(self, p: string) -> string & {Two}:
        return perform Two.two(p, 'b')
class T(B):
    fn k(self, p: string) -> string & {Two, Out}:
        return handle w(p):
            effect Ask.next(k):
                return super.m(perform Out.o(resume k))
fn main() -> None:
    let t: T = T()
    let r: string = handle t.k('p'):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Out.o(k) => resume `{k}!`
    print(r)
""",
        "p!-b\n",
    ),
    "composed_forward": (
        """fn relay(p: string) -> string & {Two}:
    return handle w0(perform Ask.next(p)):
        effect Ask.next(k) => resume `{k}!`
fn main() -> None:
    let r: string = handle relay('p'):
        effect Two.two(a, b) => resume `{a}-{b}`
    print(r)
""",
        "p!-second\n",
    ),
    "generic": (
        """fn g[T](v: T, z: T) -> T:
    let x: T = v
    let r: T = handle pick(perform Ask.next('a'), x, x):
        effect Ask.next(k):
            x := z
            return resume k
    return r
fn pick[T](a: string, b: T, c: T) -> T:
    print(a)
    return c
fn main() -> None:
    print(`{g(1, 7)}`)
    print(g('a', 'b'))
""",
        "a\n7\na\nb\n",
    ),
    "pipe": (
        """fn relay(p: string) -> string & {Two, Out}:
    return handle w(p):
        effect Ask.next(k):
            return (perform Out.o(resume k)) |> w0
fn main() -> None:
    let r: string = handle relay('p'):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Out.o(k) => resume `{k}!`
    print(r)
""",
        "p!-second\n",
    ),
    "to_string": (
        """class T:
    fn to_string(self) -> string & {Two}:
        return perform Two.two('T', 'second')
fn relay(p: string) -> string & {Two, Out}:
    let t: T = T()
    return handle w(p):
        effect Ask.next(k):
            return `<{t}>{perform Out.o(resume k)}`
fn main() -> None:
    let r: string = handle relay('p'):
        effect Two.two(a, b) => resume `{a}-{b}`
        effect Out.o(k) => resume `{k}!`
    print(r)
""",
        "<T-second>p!\n",
    ),
    "match_call": (
        """fn relay(p: string) -> string & {Out}:
    return handle w(p):
        effect Ask.next(k):
            let v: string = ''
            match w1(k):
                Ok(m) => v := m
                Err(e) => v := e
            return resume v
fn main() -> None:
    let r: string = handle relay('p'):
        effect Out.o(k) => resume `k:{k}`
    print(r)
""",
        "k:p\n",
    ),
    "match_string": (
        """fn relay(p: string) -> string & {Out}:
    return handle w(p):
        effect Ask.next(k):
            match w2(k):
                'k:p' => print('yes')
                _ => print('no')
            return resume 'x'
fn main() -> None:
    let r: string = handle relay('p'):
        effect Out.o(k) => resume `k:{k}`
    print(r)
""",
        "yes\nx\n",
    ),
    "match_resume": (
        """fn relay(p: string) -> string & {Out}:
    return handle w(p):
        effect Ask.next(k):
            match resume (perform Out.o(k)):
                'k:p' => print('got')
                _ => print('no')
            return 'end'
fn main() -> None:
    let r: string = handle relay('p'):
        effect Out.o(k) => resume `k:{k}`
    print(r)
""",
        "got\nend\n",
    ),
    "match_in_function": (
        """fn f(p: string) -> string & {Out}:
    match w1(p):
        Ok(m) => print(m)
        Err(e) => print(e)
    let v: string = ''
    match w2('q'):
        'k:q' => v := 'k:q'
        _ => v := 'no'
    return v
fn main() -> None:
    let r: string = handle f('p'):
        effect Out.o(k) => resume `k:{k}`
    print(r)
""",
        "k:p\nk:q\n",
    ),
    "match_value": (
        """fn relay(p: string) -> string & {Out}:
    return handle w(p):
        effect Ask.next(k):
            let v: string = match w1(perform Out.o(k)):
                Ok(m) => `{m}A`
                Err(e) => e
            return resume v
fn main() -> None:
    let r: string = handle relay('p'):
        effect Out.o(k) => resume ''
    print(r)
""",
        "A\n",
    ),
    "failed_try_operand": (
        """fn parse(p: string) -> Result[string, string]:
    return p == 'z' ? Err('z:bad') : Ok(p)
fn f(p: string) -> Result[string, string] & {Out}:
    let y: string = perform Out.o('k')
    let r: string = handle w(try parse(p)):
        effect Ask.next(k) => resume k
    return Ok(r)
fn main() -> None:
    let r: Result[string, string] = handle f('z'):
        effect Out.o(k) => resume k
    match r:
        Ok(v) => print(v)
        Err(e) => print(e)
""",
        "z:bad\n",
    ),
    "failed_try_operand_caught": (
        """fn parse(p: string) -> Result[string, string]:
    return p == 'z' ? Err('z:bad') : Ok(p)
fn f(p: string) -> Result[string, string] & {Out}:
    let y: string = perform Out.o('k')
    try:
        let r: string = handle w(try parse(p)):
            effect Ask.next(k) => resume k
        return Ok(r)
    catch e:
        return Err(e)
fn main() -> None:
    let r: Result[string, string] = handle f('z'):
        effect Out.o(k) => resume k
    match r:
        Ok(v) => print(v)
        Err(e) => print(e)
""",
        "z:bad\n",
    ),
    "guard_resume": (
        """fn main() -> None:
    let r: string = handle w('p'):
        effect Ask.next(k):
            return match good(k):
                Ok(m) if (resume m) == 'q' => 'q'
                Ok(m) => `other:{resume 'x'}`
                Err(e) => e
    print(r)
""",
        "other:x\n",
    ),
    "guard_perform_clause": (
        """fn relay(p: string) -> string & {Out}:
    return handle w(p):
        effect Ask.next(k):
            return match good(k):
                Ok(m) if perform Out.o(m) == 'q' => 'q'
                Ok(m) => resume `second:{m}`
                Err(e) => e
fn main() -> None:
    print(handle relay('p'):
        effect Out.o(k) => resume k)
""",
        "second:p\n",
    ),
    "ternary_callable": (
        """fn a1(x: string) -> string & {Out}:
    return `A.{perform Out.o(x)}`
fn b1(x: string) -> string & {Out}:
    return `B.{perform Out.o(x)}`
fn f(p: string) -> string & {Out}:
    try:
        perform Out.o('t')
    finally:
        print('fin')
    let g: Callable[string, string] & {Out} = perform Out.o('1') == '0' ? a1 : (perform Out.o('2') == '2' ? b1 : a1)
    return g('x')
fn main() -> None:
    print(handle f('p'):
        effect Out.o(k) => resume k)
""",
        "fin\nfin\nB.x\n",
    ),
    "class_ternary": (
        """class C:
    n: string
    fn new(n: string):
        self.n = n
fn f(p: string) -> string & {Out}:
    let a: C = C('a')
    let b: C = C('b')
    let g: C = perform Out.o('1') == '0' ? a : (perform Out.o('2') == '2' ? b : a)
    return g.n
fn main() -> None:
    print(handle f('p'):
        effect Out.o(k) => resume k)
""",
        "b\n",
    ),
    "match_template": (
        """fn main() -> None:
    let v: string = 'a'
    let r: string = handle w('c'):
        effect Ask.next(p):
            match good(`{v}{(resume 'z')}`):
                Ok(m) => v := m
                Err(m) => v := 'b'
            return v
    print(r)
""",
        "az\n",
    ),
    "match_template_in_function": (
        """fn f(a: string) -> string & {Out}:
    let v: string = ''
    match good(`{a}{(perform Out.o('q'))}`):
        Ok(m) => v := m
        Err(m) => v := 'b'
    return v
fn main() -> None:
    let r: string = handle f('a'):
        effect Out.o(p) => resume p
    print(r)
""",
        "aq\n",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_clause_calls(tmp_path: Path, name: str) -> None:
    program, expected = PROGRAMS[name]
    run_with_asan(tmp_path, PRELUDE + program, expected)
