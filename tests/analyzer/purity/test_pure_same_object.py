"""Values that are the same object in a way that is easy to miss: what the scan would accept if it did."""

from __future__ import annotations

import pytest

from tests.analyzer.purity import programs

# docs/examples/04-expert/29-pure-functions.sl
HEADER = """class Box:
    pub v: list[int32] = []
class Two:
    pub a: Box = Box()
    pub b: Box = Box()
class R:
    pub low: list[int32] = []
    pub high: list[int32] = []
class N:
    pub n: int32 = 0
fn quiet(x: int32) -> int32:
    return x + 1
fn noisy(x: int32) -> int32:
    print(x)
    return x
let G: list[int32] = [1]
"""


@pytest.fixture
def purity_errors(tmp_path):
    return lambda source: programs.errors(tmp_path, HEADER + source)


@pytest.mark.parametrize(
    ("source", "code", "line"),
    [
        pytest.param(
            """fn mk(xs: list[int32]) -> R:
    let r = R()
    r.low := xs
    r.high := xs
    return r
pure fn bad(xs: list[int32]) -> int32:
    mk(xs).low.append(1)
    return 1
""",
            "E0391",
            7,
            id="one-argument-in-two-fields-of-a-result",
        ),
        pytest.param(
            """fn mk(xs: list[int32]) -> R:
    let r = R()
    r.low := xs
    r.high := xs
    return r
pure fn bad(xs: list[int32]) -> int32:
    mk(xs).high.append(1)
    return 1
""",
            "E0391",
            7,
            id="one-argument-in-two-fields-of-a-result-second",
        ),
        pytest.param(
            """fn mk() -> Two:
    let t = Two()
    let s = Box()
    t.a := s
    t.b := s
    return t
pure fn bad(xs: list[int32]) -> int32:
    let p = mk()
    p.a.v := xs
    p.b.v.append(1)
    return 1
""",
            "E0391",
            10,
            id="a-new-object-in-two-fields-of-a-result",
        ),
        pytest.param(
            """class Deep:
    pub t: Two = Two()
class Deeper:
    pub d: Deep = Deep()
fn mk() -> Deeper:
    let t = Deeper()
    let s = Box()
    t.d.t.a := s
    t.d.t.b := s
    return t
pure fn bad(xs: list[int32]) -> int32:
    let p = mk()
    p.d.t.a.v := xs
    p.d.t.b.v.append(1)
    return 1
""",
            "E0391",
            14,
            id="a-new-object-twice-far-inside-a-result",
        ),
        pytest.param(
            """class Deep:
    pub t: Two = Two()
class Deeper:
    pub d: Deep = Deep()
fn mk(b: Box) -> Deeper:
    let t = Deeper()
    t.d.t.a := b
    return t
pure fn bad(xs: list[int32]) -> int32:
    let mine = Box()
    let p = mk(mine)
    p.d.t.a.v := xs
    mine.v.append(1)
    return 1
""",
            "E0391",
            13,
            id="an-argument-far-inside-a-result",
        ),
        pytest.param(
            """fn mk(t: Two) -> None:
    let s = Box()
    t.a := s
    t.b := s
pure fn bad(xs: list[int32]) -> int32:
    let p = Two()
    mk(p)
    p.a.v := xs
    p.b.v.append(1)
    return 1
""",
            "E0391",
            9,
            id="a-new-object-in-two-fields-of-an-argument",
        ),
        pytest.param(
            """fn mk() -> tuple[Box, Box]:
    let s = Box()
    return (s, s)
pure fn bad(xs: list[int32]) -> int32:
    let (a, b) = mk()
    a.v := xs
    b.v.append(1)
    return 1
""",
            "E0391",
            7,
            id="a-new-object-twice-in-a-tuple",
        ),
        pytest.param(
            """fn mk(t: Two) -> Box:
    let s = Box()
    t.a := s
    return s
pure fn bad(xs: list[int32]) -> int32:
    let p = Two()
    mk(p).v := xs
    p.a.v.append(1)
    return 1
""",
            "E0391",
            8,
            id="a-new-object-in-a-result-and-an-argument",
        ),
        pytest.param(
            """fn w1(a: list[int32], b: list[int32]) -> None:
    b.append(1)
fn w2(b: list[int32], a: list[int32]) -> None:
    b.append(1)
pure fn bad(xs: list[int32], c: bool) -> int32:
    let f = c ? w1 : w2
    f(xs, [])
    return 1
""",
            "E0391",
            7,
            id="same-names-in-another-order",
        ),
        pytest.param(
            """fn w1(a: list[int32], b: int32 = 1) -> None:
    let q = a
fn w2(b: list[int32], a: int32 = 1) -> None:
    b.append(1)
pure fn bad(xs: list[int32], c: bool) -> int32:
    let f = w1
    if c:
        f := w2
    f(xs, 2)
    return 1
""",
            "E0391",
            9,
            id="another-function-with-a-default",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32], c: bool) -> int32:
    let ys = xs
    let z = c and (ys := []).len() > 0
    ys.append(1)
    return 1
""",
            "E0391",
            4,
            id="assignment-after-and",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32], c: bool) -> int32:
    let ys = xs
    let z = c ? 1 : (ys := []).len()
    ys.append(1)
    return 1
""",
            "E0391",
            4,
            id="assignment-in-a-ternary",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32], c: bool) -> int32:
    let ys = xs
    if c:
        inc(1)
    else if (ys := []).len() > 0:
        inc(1)
    ys.append(1)
    return 1
fn inc(x: int32) -> int32:
    return x
""",
            "E0391",
            7,
            id="assignment-in-else-if",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32], c: bool) -> int32:
    let ys = xs
    loop c and (ys := []).len() > 0:
        c := false
    ys.append(1)
    return 1
""",
            "E0391",
            5,
            id="assignment-in-a-loop-condition",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32], o: Option[int64]) -> int32:
    let ys = xs
    let z = o ?? (ys := []).len()
    ys.append(1)
    return 1
""",
            "E0391",
            4,
            id="assignment-after-a-coalesce",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32], a: int64) -> int32:
    let ys = xs
    let z = 1 < a < (ys := []).len()
    ys.append(1)
    return 1
""",
            "E0391",
            4,
            id="assignment-in-a-chained-comparison",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32]) -> int32:
    let a = xs
    let b: list[int32] = []
    (a, b) := (b, a)
    b.append(1)
    return 1
""",
            "E0391",
            5,
            id="swap",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32]) -> int32:
    let a = xs
    let b: list[int32] = []
    let c: list[int32] = []
    (a, b, c) := (b, c, a)
    c.append(1)
    return 1
""",
            "E0391",
            6,
            id="rotation-of-three-names",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32]) -> int32:
    let a = Box()
    let b = Box()
    a.v := xs
    let (c, d) = (a, b)
    (c, d) := (d, c)
    d.v.append(1)
    return 1
""",
            "E0391",
            7,
            id="swap-of-two-objects",
        ),
        pytest.param(
            """class L:
    pub v: int32 = 0
let O: L = L()
class C:
    pub l: L = O
    pub pure fn new(self):
        self.l.v := 2
""",
            "E0390",
            7,
            id="pure-constructor-changes-a-default",
        ),
        pytest.param(
            """class L:
    pub v: int32 = 0
let O: L = L()
class A:
    pub l: L = O
class C(A):
    pub pure fn new(self):
        self.l.v := 2
""",
            "E0390",
            8,
            id="pure-constructor-changes-a-default-of-a-base",
        ),
        pytest.param(
            """class L:
    pub v: int32 = 0
let O: L = L()
class C[T]:
    pub l: L = O
    pub x: T
    pub pure fn new(self, x: T):
        self.x = x
        self.l.v := 2
""",
            "E0390",
            9,
            id="pure-constructor-of-a-generic-class",
        ),
        pytest.param(
            """class L:
    pub v: int32 = 0
let O: L = L()
class C:
    pub l: L = O
    pub fn put(self) -> None:
        self.l.v := 3
    pub pure fn new(self):
        self.put()
""",
            "E0390",
            9,
            id="pure-constructor-calls-a-method",
        ),
        pytest.param(
            """class C:
    pub l: list[int32] = G
    pub pure fn new(self):
        self.l.append(1)
""",
            "E0390",
            4,
            id="pure-constructor-appends-to-a-default",
        ),
        pytest.param(
            """class C:
    pub l: list[int32] = G
    pub pure fn new(self):
        self.l.append(1)
pure fn bad() -> int32:
    let c = C()
    return 1
""",
            "E0390",
            4,
            id="call-of-a-pure-constructor",
        ),
        pytest.param(
            """class C:
    pub static s: list[int32] = [1]
class D:
    pub l: list[int32] = C.s
    pub pure fn new(self):
        self.l.append(1)
""",
            "E0390",
            6,
            id="default-that-is-a-static-field",
        ),
        pytest.param(
            """class A:
    pub a: list[int32]
    pub fn new(a: list[int32]):
        self.a = a
class B:
    pub b: list[int32]
    pub fn new(b: list[int32]):
        self.b = b
        b.append(1)
class C(A, B):
    pub k: int32 = 1
pure fn bad(p: list[int32]) -> int32:
    let c = C(a=[], b=p)
    return 1
""",
            "E0391",
            13,
            id="argument-for-the-second-base",
        ),
        pytest.param(
            """pure fn bad(p: list[int32]) -> int32:
    fn g(t: Box) -> None:
        t.v := p
    let b = Box()
    g(b)
    b.v.append(1)
    return 1
""",
            "E0391",
            6,
            id="local-function-stores-a-captured-value",
        ),
        pytest.param(
            """pure fn bad(p: list[int32]) -> int32:
    let store: list[list[int32]] = []
    fn g(t: list[int32]) -> None:
        store.append(t)
    g(p)
    store.get(0).append(1)
    return 1
""",
            "E0391",
            6,
            id="local-function-stores-in-a-captured-value",
        ),
        pytest.param(
            """pure fn bad(p: list[int32]) -> int32:
    let s = Box()
    fn g(t: Two) -> None:
        t.a := s
    let two = Two()
    g(two)
    two.a.v := p
    s.v.append(1)
    return 1
""",
            "E0391",
            8,
            id="local-function-shares-a-captured-object",
        ),
        pytest.param(
            """fn giveG(x: int32) -> list[int32]:
    return G
fn fresh(x: int32) -> list[int32]:
    return [x]
pure fn bad() -> int32:
    fn g() -> list[int32]:
        let fs: list[Callable[int32, list[int32]]] = [fresh]
        let r: list[int32] = []
        for i in range(2):
            let f = fs.get(0)
            r := f(1)
            fs.set(0, giveG)
        return r
    g().append(1)
    return 1
""",
            "E0390",
            14,
            id="local-function-gets-another-callback-later",
        ),
        pytest.param(
            """fn put(xs: list[int32], t: Box) -> None:
    t.v := xs
fn nop(xs: list[int32], t: Box) -> None:
    inc(1)
fn inc(x: int32) -> int32:
    return x
pure fn bad(xs: list[int32]) -> int32:
    fn g(t: Box) -> None:
        let f = nop
        loop:
            f(xs, t)
            f := put
            break
    let b = Box()
    g(b)
    b.v.append(1)
    return 1
""",
            "E0391",
            16,
            id="local-function-calls-another-function-later",
        ),
        pytest.param(
            """pure fn bad(k: N) -> int32:
    k.n++
    return 1
""",
            "E0391",
            2,
            id="step-of-a-field",
        ),
        pytest.param(
            """let M: int32 = 0
pure fn bad() -> int32:
    M++
    return 1
""",
            "E0390",
            3,
            id="step-of-a-module-variable",
        ),
        pytest.param(
            """let O: N = N()
pure fn bad() -> int32:
    O.n--
    return 1
""",
            "E0390",
            3,
            id="step-of-a-field-of-a-module-object",
        ),
    ],
)
def test_a_change_through_another_name_is_an_error(purity_errors, source: str, code: str, line: int) -> None:
    found = purity_errors(source)
    assert (found[0][0], found[0][1] - HEADER.count("\n")) == (code, line), found


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """class C:
    pub l: list[int32] = []
    pub m: list[int32] = [1]
    pub pure fn new(self):
        self.l.append(1)
        self.m.append(1)
pure fn good() -> int32:
    let c = C()
    c.l.append(2)
    return 1
""",
            id="ctor-fresh",
        ),
        pytest.param(
            """class T:
    pub v: int32 = 0
    pub kids: Option[T]
    pub l: list[int32] = []
fn build(n: int32) -> T:
    let t = T()
    if n > 0:
        t.kids := build(n - 1)
    return t
pure fn good(p: list[int32]) -> int32:
    let t = build(3)
    t.v := 2
    let b = Box()
    b.v := p
    t.l.append(1)
    return t.v
""",
            id="tree",
        ),
        pytest.param(
            """pure fn good(p: list[int32]) -> int32:
    let ys = p
    ys := [...ys]
    ys.append(1)
    let a = 1
    a++
    a += 1
    let k = N()
    k.n++
    return a
""",
            id="stmt-replace",
        ),
        pytest.param(
            """pure fn good(p: list[int32]) -> int32:
    let a = [1]
    let b = [2]
    (a, b) := (b, a)
    a.append(1)
    b.append(1)
    return 1
""",
            id="swap",
        ),
        pytest.param(
            """fn w1(a: int32, b: list[int32]) -> None:
    b.append(a)
fn w2(b: int32, a: list[int32]) -> None:
    a.append(b)
pure fn good(p: list[int32], c: bool) -> int32:
    let f = c ? w1 : w2
    f(p.get(0), [1])
    return 1
""",
            id="valuecall",
        ),
        pytest.param(
            """pure fn good(p: list[int32]) -> int32:
    let acc: list[int32] = []
    fn g(x: int32) -> None:
        acc.append(x + p.get(0))
    fn h(t: list[int32], by: int32 = 2) -> None:
        t.append(by)
        g(1)
    h(acc)
    return 1
""",
            id="captures-a-parameter-and-a-new-list",
        ),
    ],
)
def test_a_change_of_a_new_object_stays_pure(purity_errors, source: str) -> None:
    assert purity_errors(source) == []
