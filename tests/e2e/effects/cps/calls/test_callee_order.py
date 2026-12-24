"""The receiver or the callee of a call is read before an argument that suspends, as ordinary code does."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20e-effect-values.sl: a clause that replaces the variable or the field does not move the call.

PRELUDE = """effect Ask:
    fn next(k: string) -> string:
        ...
effect Out:
    fn o(k: string) -> string:
        ...
class R:
    pub items: list[string] = []
    pub n: string
    pub next: Option[R] = None
    fn new(n: string):
        self.n = n
    fn one(self, k: string) -> string:
        return `{self.n}{k}`
    fn eff(self, k: string) -> string & {Out}:
        return `{self.n}{k}{perform Out.o('!')}`
    fn dfl(self, a: string, b: string = perform Out.o('d')) -> string & {Out}:
        return `{self.n}{a}{b}`
    fn me(self) -> R:
        print('me')
        return self
class Bx:
    pub r: R
    fn new(r: R):
        self.r = r
let G: R = R('g')
let GF: Callable[string, string] = lambda s: string => `f{s}`
fn swap() -> None:
    G := R('NEW')
    GF := lambda s: string => `NEW{s}`
"""

PROGRAMS = {
    "local": (
        """fn f() -> None & {Out}:
    let r = R('a')
    print(`{r.one(perform Out.o('X'))} {r.one('X')}`)
fn main() -> None:
    let r = R('a')
    let s: string = handle r.one(perform Out.o('X')):
        effect Out.o(k):
            r := R('NEW')
            return resume k
    print(`{s} {r.one('X')}`)
""",
        "aX NEWX\n",
    ),
    "global": (
        """fn f() -> None & {Out}:
    let a = G.one(perform Out.o('X'))
    G := R('g')
    print(`{a} {G.eff(perform Out.o('X'))} {G.n}`)
fn main() -> None:
    handle f():
        effect Out.o(k):
            swap()
            return resume k
""",
        "gX gX! NEW\n",
    ),
    "global_ret": (
        """fn f() -> string & {Out}:
    return G.one(perform Out.o('X'))
fn g() -> string & {Out}:
    return G.dfl(perform Out.o('X'))
fn h() -> string & {Out}:
    return G.dfl('Y')
fn main() -> None:
    let a: string = handle f():
        effect Out.o(k):
            swap()
            return resume k
    G := R('g')
    let b: string = handle g():
        effect Out.o(k):
            swap()
            return resume k
    G := R('g')
    let c: string = handle h():
        effect Out.o(k):
            swap()
            return resume k
    print(`{a} {b} {c}`)
""",
        "gX gXd gYd\n",
    ),
    "closure": (
        """fn f() -> string & {Out}:
    return GF(perform Out.o('X'))
fn main() -> None:
    let a: string = handle f():
        effect Out.o(k):
            swap()
            return resume k
    GF := lambda s: string => `f{s}`
    let b: string = handle `{GF(perform Out.o('X'))}`:
        effect Out.o(k):
            swap()
            return resume k
    print(`{a} {b}`)
""",
        "fX fX\n",
    ),
    "local_closure": (
        """fn main() -> None:
    let f: Callable[string, string] = lambda s: string => `f{s}`
    let b: string = handle `{f(perform Out.o('X'))}`:
        effect Out.o(k):
            f := lambda s: string => `NEW{s}`
            return resume k
    print(`{b} {f('X')}`)
""",
        "fX NEWX\n",
    ),
    "templates": (
        """let text: string = 'g'
let show: Callable[string, None] = lambda s: string => print(`g{s}`)
fn pair(a: string, b: string) -> string:
    return `{a}{b}`
fn join(a: string, b: string) -> None:
    print(`{a}{b}`)
fn change() -> None:
    swap()
    text := 'NEW'
    show := lambda s: string => print(`NEW{s}`)
fn reset() -> None:
    GF := lambda s: string => `f{s}`
    text := 'g'
    show := lambda s: string => print(`g{s}`)
fn f(on: bool) -> None & {Out}:
    show(`{perform Out.o('1')}`)
    reset()
    print(GF(`{perform Out.o('2')}`))
    reset()
    print(GF(on ? `{perform Out.o('3')}` : ''))
    reset()
    join(text, `{perform Out.o('4')}`)
    reset()
    join(b=`{perform Out.o('5')}`, a=text)
    reset()
    join(text, on ? `{text}{perform Out.o('6')}{text}` : '')
    reset()
    print(pair(text, `{perform Out.o('7')}` == '7' ? 'y' : 'n'))
    reset()
    print(text == `{perform Out.o('8')}` or on)
    reset()
    assert `{perform Out.o('9')}` == '9' and on
fn main() -> None:
    handle f(true):
        effect Out.o(k):
            print(k)
            change()
            return resume k
""",
        "1\ng1\n2\nf2\n3\nf3\n4\ng4\n5\nNEW5\n6\ngg6NEW\n7\ngy\n8\ntrue\n9\n",
    ),
    "field": (
        """fn f(b: Bx) -> None & {Out}:
    let x = b.r.one(perform Out.o('X'))
    b.r := R('a')
    let y = b.r.eff(perform Out.o('X'))
    print(`{x} {y} {b.r.n}`)
fn main() -> None:
    let b = Bx(R('a'))
    handle f(b):
        effect Out.o(k):
            b.r := R('NEW')
            return resume k
""",
        "aX aX! NEW\n",
    ),
    "field_list": (
        """fn f(r: R) -> None & {Out}:
    let old = r.items
    r.items.append(perform Out.o('X'))
    print(old)
    let mid = r.items
    r.items.insert(0, perform Out.o('Y'))
    print(mid)
    old.append('Z')
    print(old)
fn main() -> None:
    let r = R('a')
    handle f(r):
        effect Out.o(k):
            r.items := []
            return resume k
""",
        "[X]\n[Y]\n[X, Z]\n",
    ),
    "callrecv": (
        """fn f(b: R) -> string & {Out}:
    return b.me().one(perform Out.o('X'))
fn main() -> None:
    let r = R('a')
    let s: string = handle f(r):
        effect Out.o(k):
            print(k)
            return resume k
    print(s)
""",
        "me\nX\naX\n",
    ),
    "callrecv_chain": (
        """fn side(k: string) -> int32:
    print(`side {k}`)
    return 0
fn f(b: R) -> None & {Out}:
    b.me().items.insert(perform Out.o('X') == 'X' ? 0 : 1, side('v') == 0 ? 'v' : 'w')
fn main() -> None:
    let r = R('a')
    let old = r.items
    handle f(r):
        effect Out.o(k):
            print(k)
            r.items := []
            return resume k
    print(old)
    print(r.items)
""",
        "me\nX\nside v\n[v]\n[]\n",
    ),
    "twice": (
        """fn main() -> None:
    let r = R('a')
    let n = 0
    let s: string = handle r.one(perform Ask.next('')):
        effect Ask.next(k):
            n := n + 1
            r := R(`NEW{n}`)
            let a: string = resume 'X'
            n := n + 1
            r := R(`NEW{n}`)
            return `{a} {resume 'Y'}`
    print(`{s} {r.n}`)
""",
        "aX aY NEW2\n",
    ),
    "generic": (
        """protocol On:
    fn one(self, k: string) -> string:
        ...
fn g[T: On](t: T, u: T) -> string & {Out}:
    let v = t
    let s = v.one(perform Out.o('X'))
    v := u
    return s
fn main() -> None:
    let s: string = handle g(R('a'), R('b')):
        effect Out.o(k) => resume k
    print(s)
""",
        "aX\n",
    ),
    "arg_assign": (
        """fn f() -> string & {Out}:
    let r = R('a')
    let s = r.one((r := R('b')).n == 'b' ? (perform Out.o('X')) : 'no')
    return `{s} {r.n}`
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k) => resume k
    print(s)
""",
        "aX b\n",
    ),
    "makecl": (
        """fn mk() -> Callable[string, string]:
    print('mk')
    return lambda s: string => `f{s}`
fn f() -> string & {Out}:
    let c = mk()
    return c(perform Out.o('X'))
fn main() -> None:
    let s: string = handle f():
        effect Out.o(k):
            print(k)
            return resume k
    print(s)
""",
        "mk\nX\nfX\n",
    ),
}


@pytest.mark.parametrize("name", list(PROGRAMS))
def test_callee_is_read_first(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, PRELUDE + source, expected)


def test_variables_of_another_module_are_read_first(tmp_path: Path) -> None:
    (tmp_path / "lib.sl").write_text(
        """class W:
    pub x: list[string] = []
    pub n: string
    fn new(n: string):
        self.n = n
    pub fn one(self, k: string) -> string:
        return `{self.n}{k}`
let V: list[string] = ['v']
let C: W = W('a')
let F: Callable[string, string] = lambda x: string => `f{x}`
fn mk(s: string) -> string:
    return s
fn set_all(n: string) -> None:
    V := [n]
    C := W(n)
    F := lambda x: string => `{n}{x}`
export V, W, C, F, mk, set_all
"""
    )
    run_with_asan(
        tmp_path,
        """import lib
effect Out:
    fn o(k: string) -> string:
        ...
fn work() -> None & {Out}:
    let v = lib.V
    let x = lib.C.x
    lib.V.append(perform Out.o('1'))
    print(v)
    lib.set_all('b')
    let y = lib.C.x
    lib.C.x.append(perform Out.o('2'))
    print(`{x} {y}`)
    lib.set_all('c')
    print(lib.C.one(perform Out.o('3')))
    lib.set_all('d')
    print(lib.F(perform Out.o('4')))
    print(lib.mk(perform Out.o('5')))
fn main() -> None:
    handle work():
        effect Out.o(k):
            lib.set_all('NEW')
            return resume k
""",
        "[v, 1]\n[] [2]\nc3\nd4\n5\n",
    )
