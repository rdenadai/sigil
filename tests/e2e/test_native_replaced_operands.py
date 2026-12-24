"""A value that an expression read from a variable stays alive when a later part of it replaces the variable."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, compile_program, run_asan_binary, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `reset` replaces each variable of the module and every object that the variables hold.
VARIABLES = """class It:
    pub s: string
    pub xs: list[string]
    fn new(s: string, xs: list[string]):
        self.s = s
        self.xs = xs
    pub fn touch(self, n: int32) -> string:
        return `{self.s}{n}`
fn it(s: string) -> It:
    return It(s, [s, `{s}2`])
let G: It = it(`g{1}`)
let S: string = `s{1}`
let Q: Option[string] = `q{1}`
let U: Union[string, int32, complex] = `u{1}`
let J: any[It] = any(it(`j{1}`), it(`k{1}`))
let F: Callable[string, int32, string] = lambda x, n => `f{x}{n}`
let L: list[string] = [`l{1}`, `l{2}`]
let R: Result[string, string] = Ok(`r{1}`)
let D: map[string, string] = {`a`: `v{1}`}
let N: int32 = 0
fn reset() -> int32:
    N := N + 1
    G := it(`G{N}`)
    S := `S{N}`
    Q := `Q{N}`
    U := `U{N}`
    J := any(it(`J{N}`), it(`K{N}`))
    let w = `w{N}`
    F := lambda x, n => `{w}{x}{n}`
    L := [`L{N}`]
    R := Ok(`R{N}`)
    D := {`a`: `V{N}`}
    return 7
fn show(s: string, n: int32) -> string:
    return `{s}:{n}`
fn us(u: Union[string, int32, complex], n: int32) -> string:
    return match u:
        s: string => `{s}:{n}`
        _ => 'no'
fn sj(j: any[It], n: int32) -> any[string]:
    return j.s
fn dec(f: Callable[int32, string]) -> Callable[int32, string]:
    let s = S
    return lambda n => show(s, n)
"""


@pytest.mark.parametrize(
    ("main", "expected"),
    [
        pytest.param(
            """fn main() -> None:
    print(J.touch(reset()))
    print(J.s == show('J1', reset()))
    print(sj(J, reset()))
    print(any(S, show('x', reset())))
    print(all(S, S) == show(S, reset()))
""",
            """any('j17', 'k17')
any(false, false)
any('J2', 'K2')
any('S3', 'x:7')
all(false, false)
""",
            id="junctions",
        ),
        pytest.param(
            """fn main() -> None:
    print(us(U, reset()))
    print(us(U, reset()))
    let l: list[Union[string, int32, complex]] = [U, reset()]
    print(match l.get(0):
        s: string => s
        _ => 'no')
""",
            """u1:7
U1:7
U2
""",
            id="unions",
        ),
        pytest.param(
            """fn main() -> None:
    print(Q ?? show('x', reset()))
    print([Q ?? 'n', show('x', reset())])
    print(Q?.len() ?? reset())
    let (a, b) = (Q, reset())
    print(a ?? 'none')
    let t: tuple[Option[string], Result[string, string], int32] = (Q, R, reset())
    let (q, r, n) = t
    print(q ?? 'none')
""",
            """q1
[q1, x:7]
2
Q1
Q2
""",
            id="options-and-tuples",
        ),
        pytest.param(
            """fn main() -> None:
    print(D.get('a', S))
    print(show(D.get('a', S), reset()))
    D.set(show('k', reset()), 'z')
    print(D)
    let m = {S: `{reset()}`, `z{reset()}`: S}
    print(m)
""",
            """v1
v1:7
{a: V2}
{S2: 7, z7: S4}
""",
            id="maps",
        ),
        pytest.param(
            """fn main() -> None:
    print(F(S, reset()))
    let g = F
    print(g(S, reset()))
    print(S |> F(reset()))
""",
            """fs17
w1S17
w2S27
""",
            id="closures-and-pipes",
        ),
        pytest.param(
            """fn main() -> None:
    print(G.xs.get(reset() - 7))
    G.xs.append(show(S, reset()))
    print(G.xs)
    for s in G.xs:
        print(show(s, reset()))
    for s in L:
        L := [`n{1}`]
        print(s)
""",
            """g1
[G2, G22]
G2:7
G22:7
L4
""",
            id="receivers-and-loops",
        ),
        pytest.param(
            """fn gen() -> Iterator[string]:
    yield S
    yield show(S, reset())
    for s in L:
        reset()
        yield s
fn main() -> Result[None, PipelineError]:
    for s in gen():
        print(show(s, reset()))
    return Ok(None)
""",
            """s1:7
S1:7:7
L3:7
""",
            id="generators",
        ),
        pytest.param(
            """effect Ask:
    fn ask(s: string, n: int32) -> string:
        ...
fn use() -> string & {Ask}:
    let a = perform Ask.ask(S, reset())
    let b = perform Ask.ask(a, reset())
    let c = show(S, reset())
    return show(S, 1) == b ? b : `{b} {c}`
fn main() -> None:
    let r = handle use():
        effect Ask.ask(s, n) => resume show(s, reset() + n)
    print(r)
    print(show(S, reset()))
    let q = handle use():
        effect Ask.ask(s, n):
            let v = resume show(S, reset())
            return show(v, reset())
    print(q)
    let h = handle use():
        effect Ask.ask(s, n) => abort show(S, reset())
    print(h)
""",
            """s1:14:14 S4:7
S5:7
S9:7 S10:7:7:7
S14:7
""",
            id="effects",
        ),
        pytest.param(
            """async fn w(x: int32) -> int32:
    return reset() + x
async fn main() -> None:
    print(show(S, await w(1)))
    print([S, `{await w(1)}`])
    print(G.touch(await w(1)))
    print(F(S, await w(1)))
    print(us(U, await w(1)))
    print({S: S, `{await w(2)}`: S})
    print(show(S, await w(await w(N))))
    G.xs.append(show(S, await w(1)))
""",
            """s1:8
[S1, 8]
G28
w3S38
U4:8
{S5: S5, 9: S6}
S6:20
""",
            id="async",
        ),
        pytest.param(
            """fn pair[A, B](a: A, b: B) -> tuple[A, B]:
    return (a, b)
fn first[A, B](t: tuple[A, B]) -> A:
    let (a, b) = t
    return a
fn main() -> None:
    print(pair(S, reset()))
    print(us(first(pair(U, reset())), reset()))
    print(first(pair(Q, pair(S, reset()))) ?? 'none')
    print(first(pair(G, reset())).s)
    print(first(pair(G.xs, reset())))
    print(pair(first(pair(S, reset())), reset()))
""",
            """(s1, 7)
U1:7
Q3
G4
[G5, G52]
(S6, 7)
""",
            id="generics",
        ),
        pytest.param(
            """fn main() -> None:
    print(`{S} {reset()} {S}`)
    print(S == show(S, reset()))
    print(S < show(S, reset()) < S)
    print(S in [S, show(S, reset())])
    print(1 == 1 and S == show(S, reset()))
    print(match show(S, reset()):
        x if x == S => S
        _ => show(S, reset()))
""",
            """s1 7 S1
false
true
true
false
S6:7
""",
            id="templates-and-comparisons",
        ),
    ],
)
def test_later_operand_replaces_a_variable(tmp_path: Path, main: str, expected: str) -> None:
    # Coverage: docs/examples/01-basics/07-functions.sl
    run_with_asan(tmp_path, VARIABLES + main, expected)


FIELDS = """fn mk(n: int32) -> string:
    return `m{n}`
class K:
    pub s: string
    fn new(s: string):
        self.s = s
    pub fn drop(self, x: string) -> string:
        self.s := `d{x}`
        return x
    pub fn swap(self, x: string) -> string:
        let old = self.s
        self.s := x
        return old
    pub fn reset(self) -> string:
        self.s := `r{1}`
        return self.s
let S: string = mk(100)
let O: K = K(mk(200))
let L: list[string] = [mk(300)]
fn nw(x: string) -> string:
    O := K(mk(50))
    return `n{x}`
fn reset2() -> string:
    S := `q{1}`
    return S
"""


@pytest.mark.parametrize(
    ("main", "expected"),
    [
        pytest.param(
            """fn go() -> string:
    return (O.s := nw(O.s))
fn main() -> None:
    print(go())
    let t = ((O.s := nw(O.s)), 1)
    print(t)
    let x = 1 == 1 ? (O.s := nw(O.s)) : mk(3)
    print(x)
    let l = [(O.s := nw(O.s)), (O.s := nw(O.s))]
    print(l)
    print(`{(O.s := nw(O.s))}`)
    O.s := nw(O.s)
    let z = S := (O.s := nw(O.s))
    print(match (O.s := nw(O.s)):
        s if s == mk(4) => s
        _ => mk(5))
""",
            """nm200
(nm50, 1)
nm50
[nm50, nm50]
nm50
m5
""",
            id="assigned-value",
        ),
        pytest.param(
            """async fn w(x: string) -> string:
    return nw(x)
async fn main() -> None:
    for i in 0..3:
        print((O.s := await w(O.s)))
        let z = (O.s := await w(O.s))
        print(z)
""",
            """nm200
nm50
nm50
nm50
nm50
nm50
""",
            id="after-await",
        ),
        pytest.param(
            """fn main() -> None:
    print((K(mk(1)).s := mk(2)))
""",
            """m2
""",
            id="new-object",
        ),
        pytest.param(
            """fn main() -> None:
    let o = K(mk(1))
    print((o := K(mk(2))).drop((o := K(mk(3))).swap(mk(4))))
    print((o := K(mk(2))).swap((o := K(mk(3))).swap(mk(4))))
    print((O := K(mk(5))).swap(nw(mk(6))))
    print((true ? O : o).swap(nw(mk(7))))
    print((O := K(mk(8))).s == nw(mk(9)))
    let f = (O := K(mk(8))).s
    O := K(mk(1))
    print(f)
""",
            """m3
m2
m5
m50
false
m8
""",
            id="assigned-receiver",
        ),
    ],
)
def test_assigned_field_outlives_its_object(tmp_path: Path, main: str, expected: str) -> None:
    # Coverage: docs/examples/02-intermediate/11-classes.sl
    run_with_asan(tmp_path, FIELDS + main, expected)


def test_variables_and_fields_of_another_module(tmp_path: Path) -> None:
    # Coverage: docs/examples/02-intermediate/12-modules-and-imports.sl
    (tmp_path / "store.sl").write_text(
        """export class Item:
    pub name: string
    fn new(name: string):
        self.name = name
    pub fn rename(self) -> int32:
        self.name := `r{len(self.name)}x`
        return 5
    pub fn many(self, n: int32) -> string:
        return `{self.name}{n}`
export let G: list[int32] = [1]
export let S: string = `s{1}`
export let I: Item = Item(`i{1}`)
export let F: Callable[int32, string] = lambda x => `f{x}`
export fn reset() -> int32:
    G := [2]
    S := `s{2}`
    I := Item(`i{2}`)
    let w = `w{3}`
    F := lambda x => `{w}{x}`
    return 5
export fn show(s: string, n: int32) -> string:
    return `{s} {n}`
export fn pair[T](a: T, n: int32) -> list[T]:
    return [a, a]
"""
    )
    program = tmp_path / "program.sl"
    program.write_text(
        """import store
import store as st
from store import G, S, I, F, reset, show, Item
from store import S as T

fn main() -> None:
    print(store.show(store.S, store.reset()))
    print(show(S, reset()))
    print(show(T, reset()))
    print(store.show(st.S, st.reset()))
    print(store.F(store.reset()))
    print(F(reset()))
    print([store.S, `{store.reset()}`])
    print(store.I.many(store.reset()))
    print(I.many(reset()))
    print(st.G.get(store.reset() - 5))
    store.G.append(store.reset())
    G.append(reset())
    print(G)
    print(show(I.name, I.rename()))
    print(show(store.I.name, store.I.rename()))
    let k = Item(`k{1}`)
    print(show(k.name, k.rename()))
    print([k.name, `{k.rename()}`])
    print(store.pair(store.S, store.reset()))
    print(store.S |> show(reset()))
    print(store.S == `s{store.reset() - 3}`)
"""
    )
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 0, result.stderr
    checked = run_asan_binary(asan_binary(tmp_path, tmp_path / "build/program.ll"))
    assert (
        checked.stdout
        == """s1 5
s2 5
s2 5
s2 5
w35
w35
[s2, 5]
i25
i25
2
[2]
i2 5
r2x 5
k1 5
[r2x, 5]
[s2, s2]
s2 5
true
"""
    )


def test_later_operand_increments_a_junction(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """let values: any[int32] = any(1, 2)
fn first(a: any[int32], b: int32) -> any[int32]:
    return a
fn both(a: any[int32], b: any[int32]) -> any[int32]:
    return a
fn increment() -> int32:
    values++
    return 3
fn main() -> None:
    print(first(values, increment()))
    print(both(values, values++))
    let own = any(5, 6)
    print(both(own, own++))
    print(values)
""",
        "any(1, 2)\nany(2, 3)\nany(5, 6)\nany(3, 4)\n",
    )


def test_text_of_an_object_replaces_a_variable(tmp_path: Path) -> None:
    # Coverage: docs/examples/01-basics/05-strings-and-interpolation.sl
    run_with_asan(
        tmp_path,
        """let S: string = `s{1}`
class P:
    pub n: int32
    fn new(n: int32):
        self.n = n
    fn to_string(self) -> string:
        S := `S{self.n}`
        return `P{self.n}`
let O: P = P(1)
fn two(a: string, b: string) -> string:
    return `{a}|{b}`
fn np(n: int32) -> P:
    O := P(n)
    return O
fn main() -> None:
    let p = P(5)
    print(`{S} {p} {S}`)
    print(two(S, `{p}`))
    print(two(S, string(p)))
    print(`{O} {np(3)}`)
    print([O, np(4)])
    print((O, np(6)))
    print(`{S}{[p]}`)
    print(S == `{P(9)}`)
""",
        "s1 P5 S5\nS5|P5\nS5|P5\nP1 P3\n[P3, P4]\n(P4, P6)\nS6[P5]\nfalse\n",
    )


def test_a_dropped_generator_replaces_a_variable(tmp_path: Path) -> None:
    # The assignment releases the generator, whose `finally` replaces the string that was read before.
    run_with_asan(
        tmp_path,
        """let S: string = `s{1}`

fn reset() -> int32:
    S := `S{2}`
    return 7

fn numbers() -> Iterator[string]:
    try:
        yield `a{1}`
        yield `b{1}`
    finally:
        reset()

class Holder:
    pub i: Iterator[string]

    fn new(i: Iterator[string]):
        self.i = i

fn first(a: string, h: Holder) -> string:
    return a

fn text(a: string, h: Option[Holder]) -> string:
    return a

fn main() -> None:
    let h = Holder(numbers())
    let other = Holder(numbers())
    print(next(h.i))
    print(first(S, h := other))
    let o: Option[Holder] = other
    h := Holder(numbers())
    print(next((o ?? h).i))
    print(text(S, o := None))
    print(S)
""",
        "Ok(a1)\ns1\nOk(a1)\nS2\nS2\n",
    )
