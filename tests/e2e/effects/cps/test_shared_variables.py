"""A handler and the computation it handles use the same variables of the function around them."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: a clause changes variables of its function.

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
    "clause_writes": (
        """fn main() -> None:
    let x: string = 'old'
    let r: string = handle `{perform Ask.next('a')}{x}`:
        effect Ask.next(k):
            x := 'new'
            return resume k
    print(`{r} {x}`)
""",
        "anew new\n",
    ),
    "nested_count": (
        """fn main() -> None:
    let n: int32 = 0
    let r: string = handle w(handle w('i'):
        effect Ask.next(k):
            n := n + 1
            return resume k):
        effect Ask.next(k) => resume k
    print(`{r} {n}`)
""",
        "i 1\n",
    ),
    "in_effectful": (
        """fn f() -> string & {Out}:
    let x: string = perform Out.o('old')
    let r: string = handle `{perform Ask.next('a')}{x}`:
        effect Ask.next(k):
            x := 'new'
            return resume k
    return `{r} {x}`
fn main() -> None:
    print(handle f():
        effect Out.o(k) => resume k)
""",
        "anew new\n",
    ),
    "nested_effectful": (
        """fn f() -> string & {Out}:
    let n: int32 = 0
    let y: string = perform Out.o('z')
    let r: string = handle w(handle w('i'):
        effect Ask.next(k):
            n := n + 1
            return resume k):
        effect Ask.next(k) => resume k
    return `{r} {n}`
fn main() -> None:
    print(handle f():
        effect Out.o(k) => resume k)
""",
        "i 1\n",
    ),
    "in_clause": (
        """fn main() -> None:
    let r: string = handle w2('p'):
        effect Out.o(p):
            let x: string = 'old'
            let r: string = handle `{perform Ask.next('a')}{x}`:
                effect Ask.next(k):
                    x := 'new'
                    return resume k
            return `{r} {x}`
    print(r)
""",
        "anew new\n",
    ),
    "twice": (
        """fn main() -> None:
    let n: int32 = 0
    let r: string = handle `{perform Ask.next('x')}{n}`:
        effect Ask.next(k):
            n := n + 1
            let a: string = resume k
            n := n + 1
            let b: string = resume k
            return `{a} {b}`
    print(`{r}|{n}`)
""",
        "x1 x2|2\n",
    ),
    "forward_twice": (
        """fn f() -> string & {Out}:
    let x: string = 'old'
    let r: string = handle `{perform Out.o('b')}{perform Ask.next('')}{x}`:
        effect Ask.next(k):
            x := 'new'
            return resume k
    return r
fn main() -> None:
    print(handle f():
        effect Out.o(k):
            let a: string = resume 'b1'
            let b: string = resume 'b2'
            return `{a};{b}`)
""",
        "b1new;b2new\n",
    ),
    "method_self": (
        """class C:
    n: int32
    fn new(n: int32):
        self.n = n
    fn go(self) -> string:
        let r: string = handle `{perform Ask.next('a')}{self.n}`:
            effect Ask.next(k):
                self.n := self.n + 1
                return resume k
        return `{r} {self.n}`
fn main() -> None:
    let c: C = C(1)
    print(c.go())
""",
        "a2 2\n",
    ),
    "three_levels": (
        """fn main() -> None:
    let n: int32 = 0
    let r: string = handle w(handle w(handle w('i'):
        effect Ask.next(k):
            n := n + 1
            return resume `a`):
        effect Ask.next(k):
            n := n + 1
            return resume `{k}b`):
        effect Ask.next(k):
            n := n + 1
            return resume `{k}c`
    print(`{r} {n}`)
""",
        "abc 3\n",
    ),
    "loop_effectful": (
        """fn f() -> string & {Out}:
    let n: int32 = 0
    let s: string = ''
    for i in 0..3:
        s := handle `{s}{perform Ask.next(perform Out.o('a'))}{n}`:
            effect Ask.next(k):
                n := n + 1
                return resume k
    return `{s} {n}`
fn main() -> None:
    print(handle f():
        effect Out.o(k) => resume k)
""",
        "a1a2a3 3\n",
    ),
    "default_operand_nested": (
        """class T:
    fn m(self, a: string, b: string = perform Out.o('d')) -> string & {Out}:
        return `{b}.{a}`
fn wrap(a: string) -> string:
    return `<{a}>`
fn f() -> string & {Out}:
    let t: T = T()
    let n: int32 = 0
    let r: string = wrap(t.m(handle w('i'):
        effect Ask.next(k):
            n := n + 1
            return resume k))
    return `{r} {n}`
fn main() -> None:
    print(handle f():
        effect Out.o(k) => resume k)
""",
        "<d.i> 1\n",
    ),
    "lambda_captured": (
        """fn call(f: Callable[string, string]) -> string:
    return f('o')
fn main() -> None:
    let x: string = 'o'
    let f: Callable[string, string] = lambda p: string => handle `{perform Ask.next('a')}{x}{p}`:
        effect Ask.next(k) => resume k
    print(f('o'))
""",
        "aoo\n",
    ),
    "local_fn_captured": (
        """fn main() -> None:
    let x: string = 'o'
    fn f(p: string) -> string:
        let y: string = p
        let r: string = handle `{perform Ask.next('a')}{x}{y}`:
            effect Ask.next(k):
                y := 'q'
                return resume k
        return `{r}/{x}`
    print(f('p'))
""",
        "aoq/o\n",
    ),
    "local_fn_eff_captured": (
        """fn go() -> string & {Out}:
    let x: string = perform Out.o('o')
    fn f(p: string) -> string & {Out}:
        let y: string = perform Out.o(p)
        let r: string = handle `{perform Ask.next('a')}{x}{y}`:
            effect Ask.next(k):
                y := 'q'
                return resume k
        return `{r}/{x}`
    return f('p')
fn main() -> None:
    print(handle go():
        effect Out.o(k) => resume k)
""",
        "aoq/o\n",
    ),
    "local_recursive": (
        """fn main() -> None:
    let x: string = '.'
    fn f(n: int32) -> string:
        return n == 3 ? 'p' : handle w(`{n}`):
            effect Ask.next(k) => resume `{k}{x}{f(n + 1)}`
    print(f(0))
""",
        "0.1.2.p\n",
    ),
    "local_fn_write_captured": (
        """fn main() -> None:
    let x: list[string] = ['o']
    fn f() -> string:
        let r: string = handle `{perform Ask.next('a')}{x.get(x.len() - 1)}`:
            effect Ask.next(k):
                x.append('new')
                return resume k
        return r
    print(f())
""",
        "anew\n",
    ),
    "second_perform": (
        """fn main() -> None:
    let x: string = 'a'
    let r: string = handle `{(perform Ask.next('a'))}{(perform Ask.next('c'))}{x}`:
        effect Ask.next(p):
            x := p == 'c' ? 'q' : 'n'
            return (resume p)
    print(r)
""",
        "acq\n",
    ),
    "argument": (
        """fn f0(b: string) -> string & {Ask}:
    let y: string = perform Ask.next(b)
    return 'a'
fn main() -> None:
    let x: string = 'a'
    let r: string = handle `{f0((perform Ask.next('n')))}{x}`:
        effect Ask.next(p):
            x := p == 'q' ? 'q' : 'n'
            return (resume 'q')
    print(r)
""",
        "aq\n",
    ),
    "forwarded": (
        """fn f0(a: string, b: string) -> string & {Out}:
    return handle (perform Ask.next('a')):
        effect Ask.next(p):
            let v: string = (perform Out.o(b))
            return 'a'
fn main() -> None:
    let x: string = 'a'
    let r: string = handle `{f0('a', (perform Ask.next('q')))}{x}`:
        effect Ask.next(p):
            return (resume p)
        effect Out.o(p):
            x := p
            return (resume p)
    print(r)
""",
        "aq\n",
    ),
    "between_resumes": (
        """fn main() -> None:
    let x: string = ''
    let r: string = handle `{(perform Out.o('q'))}{x}`:
        effect Out.o(p):
            let a: string = resume 'a'
            x := 'z'
            let b: string = resume 'b'
            return `{a}{b}`
    print(r)
""",
        "abz\n",
    ),
    "outer_copies": (
        """fn count() -> string & {Out}:
    let x: string = ''
    return handle `{(perform Ask.next('a'))}{x}`:
        effect Ask.next(k):
            x := `{x}{(perform Out.o(k))}`
            return resume `{x}{k}`
fn main() -> None:
    let r: string = handle count():
        effect Out.o(k):
            let a: string = resume '1'
            let b: string = resume '2'
            return `{a} {b}`
    print(r)
""",
        "1a1 2a2\n",
    ),
    "gen_plain": (
        """fn wp[T](v: T) -> T & {Ask}:
    perform Ask.next('a')
    return v
fn g[T](v: T, z: T) -> T:
    let x: T = v
    let r: T = handle wp(z):
        effect Ask.next(k):
            x := z
            return resume k
    return r
fn main() -> None:
    print(`{g(1, 7)}`)
    print(g('a', 'b'))
""",
        "7\nb\n",
    ),
    "deep_clauses": (
        """fn main() -> None:
    let n: int32 = 0
    let r: string = handle w2('p'):
        effect Out.o(a):
            n := n + 1
            let q: string = handle w('1'):
                effect Ask.next(b):
                    n := n + 1
                    let z: string = handle w('2'):
                        effect Ask.next(c):
                            n := n + 1
                            let y: string = handle w('3'):
                                effect Ask.next(d):
                                    n := n + 1
                                    return resume `{a}{b}{c}{d}`
                            return resume y
                    return resume z
            return resume q
    print(`{r} {n}`)
""",
        "p123 4\n",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_shared_variables(tmp_path: Path, name: str) -> None:
    program, expected = PROGRAMS[name]
    run_with_asan(tmp_path, PRELUDE + program, expected)
