"""Arithmetic through the core protocols, as in 03-advanced/16j-arithmetic-protocols.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

PROGRAMS = {
    "operators_and_compound_assignment": (
        """class Money:
    pub cents: int64
    pub fn new(cents: int64):
        self.cents = cents
    pub fn add(self, other: Money) -> Money:
        return Money(self.cents + other.cents)
    pub fn subtract(self, other: Self) -> Self:
        return Money(self.cents - other.cents)
    pub fn multiply(self, other: Self) -> Self:
        return Money(self.cents * other.cents)
    pub fn divide(self, other: Self) -> Self:
        return Money(self.cents // other.cents)
    pub fn negate(self) -> Self:
        return Money(-self.cents)
fn total[T: Addable](first: T, rest: list[T]) -> T:
    let sum = first
    for value in rest:
        sum += value
    return sum
fn main() -> None:
    let a = Money(5)
    let b = Money(7)
    print((a + b).cents)
    print((a - b).cents)
    print((a * b).cents)
    print((b / a).cents)
    print((-a).cents)
    let c = a
    a += b
    print(a.cents)
    print(c.cents)
    a -= b
    a *= b
    a /= b
    print((a + b * c - -c).cents)
    print(total(a, [b, c]).cents)
    print(total(1, [2, 3]))
    print(total(1.5, [2.0, 3.0]))
    print(total(byte(100), [byte(100)]))
""",
        "12\n-2\n35\n1\n-5\n12\n5\n45\n17\n6\n6.5\n200\n",
    ),
    "records": (
        """fn add2[T: Addable](a: T, b: T) -> T:
    let r = a + b
    r += b
    return r
type Small = int32 where value < 10
@derive(Addable, Subtractable, Negatable)
record V:
    x: int32
    y: float64
@derive(Addable)
record W[T]:
    v: V
    t: T
    c: complex
    m: Matrix[float64]
@derive(Addable)
record S:
    s: Small
fn total[T: Addable](first: T, rest: list[T]) -> T:
    let sum = first
    for value in rest:
        sum += value
    return sum
fn main() -> None:
    let v = V { x: 1, y: 2.5 }
    print(v + v)
    print(v - v)
    print(-v)
    v += v
    print(v)
    print(total(v, [v, v]))
    let m0: Matrix[float64] = m![1.0, 2.0]
    let w = W[int64] { v: v, t: int64(4), c: complex(1.0, 2.0), m: m0 }
    print(w + w)
    print(-w.v)
    w += w
    print(w)
    print(add2(w, w + w))
    print(S { s: 4 } + S { s: 5 })
""",
        "V { x: 2, y: 5 }\nV { x: 0, y: 0 }\nV { x: -1, y: -2.5 }\nV { x: 2, y: 5 }\nV { x: 6, y: 15 }\nW { v: V { x: 4, y: 10 }, t: 8, c: 2+4i, m: [2, 4] }\nV { x: -2, y: -5 }\nW { v: V { x: 4, y: 10 }, t: 8, c: 2+4i, m: [2, 4] }\nW { v: V { x: 20, y: 50 }, t: 40, c: 10+20i, m: [10, 20] }\nS { s: 9 }\n",
    ),
    "derived_methods_of_a_class": (
        """type Small = int32 where value < 10
@derive(Stringable, Addable)
class Inner:
    pub q: complex
    pub fn new(q: complex):
        self.q = q
@derive(Stringable, Addable, Subtractable)
class P:
    pub x: int32
    y: float64
    m: Matrix[float64] = m![1.0, 2.0]
    pub s: Small = 1
    pub fn new(x: int32, y: float64):
        self.x = x
        self.y = y
@derive(Stringable, Addable, Negatable)
class G[T]:
    pub v: T
    i: Inner = Inner(complex(1.0, 0.0))
    pub fn new(v: T):
        self.v = v
    pub fn negate(self) -> Self:
        return self
fn add2[T: Addable](a: T, b: T) -> T:
    let r = a + b
    r += b
    return r
fn main() -> None:
    let p = P(1, 2.0)
    print(p + p)
    print(p - p)
    let g = G(5)
    print(g + g)
    print(add2(g, g))
    print(add2(G(P(1, 1.0)), G(P(1, 1.0) - P(1, 1.0))))
    let s = G('a')
    print(-s)
""",
        "P { x: 2, y: 4, m: [2, 4], s: 2 }\nP { x: 0, y: 0, m: [0, 0], s: 0 }\nG { v: 10, i: Inner { q: 2+0i } }\nG { v: 15, i: Inner { q: 3+0i } }\nG { v: P { x: 1, y: 1, m: [1, 2], s: 1 }, i: Inner { q: 3+0i } }\nG { v: a, i: Inner { q: 1+0i } }\n",
    ),
    "fields_and_globals_as_targets": (
        """class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M:
        print('add')
        return M(self.c + other.c)
class Acc:
    pub total: M = M(1)
    pub static sum: M = M(0)
    pub fn put(self, m: M) -> None:
        self.total += m
        Acc.sum += m
let glob = M(100)
let acc = Acc()
fn pick(xs: list[Acc]) -> list[Acc]:
    print('pick')
    return xs
fn swap() -> M:
    glob := M(1000)
    return M(1)
fn main() -> None:
    let a = Acc()
    a.put(M(4))
    a.total += M(5)
    print(a.total.c)
    print(Acc.sum.c)
    let xs = [a, Acc()]
    pick(xs).get(0).total += M(10)
    print(a.total.c)
    glob += M(5)
    print(glob.c)
    glob += swap()
    print(glob.c)
    acc.total += M(7)
    print(acc.total.c)
    let m = M(1)
    let r = (m += M(2))
    print(r.c + m.c)
    let s = glob + swap()
    print(s.c)
""",
        "add\nadd\nadd\n10\n4\npick\nadd\n20\nadd\n105\nadd\n106\nadd\n8\nadd\n6\nadd\n107\n",
    ),
    "effects": (
        """effect Log:
    fn log(x: int64) -> None:
        ...
class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M & {Log}:
        perform Log.log(other.c)
        return M(self.c + other.c)
class H:
    pub m: M = M(1)
fn work() -> int64 & {Log}:
    let a = M(1) + M(2)
    a += M(3)
    let h = H()
    h.m += a
    h.m += h.m + a
    let hs = [h]
    hs.get(0).m += a + a
    return h.m.c
fn main() -> None:
    let r = handle work():
        effect Log.log(x):
            print(x)
            return resume None
    print(r)
""",
        "2\n3\n6\n6\n13\n6\n12\n32\n",
    ),
    "async_functions": (
        """class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M:
        return M(self.c + other.c)
class H:
    pub m: M = M(1)
async fn load(n: int64) -> M:
    return M(n)
async fn main() -> None:
    let a = M(1) + await load(2)
    a += await load(3)
    let h = H()
    let hs = [h]
    h.m += await load(4)
    hs.get(0).m += (await load(5)) + a
    print(a.c)
    print(h.m.c)
""",
        "6\n16\n",
    ),
    "junctions": (
        """class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M:
        return M(self.c + other.c)
    pub fn negate(self) -> M:
        return M(-self.c)
    pub fn equals(self, other: M) -> bool:
        return self.c == other.c
fn main() -> None:
    print(any(M(1), M(2)) + M(3) == M(5))
    print(M(3) + any(M(1), M(2)) == M(5))
    print(any(M(1), M(2)) + any(M(3), M(4)) == M(6))
    print(-any(M(1), M(2)) == M(-2))
""",
        "any(false, true)\nany(false, true)\nany(false, false, false, true)\nany(false, true)\n",
    ),
    "overrides": (
        """class A:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: A) -> A:
        return A(self.c + other.c)
class B(A):
    pub fn new(c: int64):
        super(c)
    pub override fn add(self, other: A) -> A:
        return B(self.c * 100 + other.c)
class C(A):
    pub fn new(c: int64):
        super(c)
fn main() -> None:
    let a: A = B(1)
    print((a + A(2)).c)
    print((C(1) + C(2)).c)
    print((C(1) + B(2)).c)
    let c = C(1)
    print((c + c).c)
""",
        "102\n3\n3\n2\n",
    ),
    "bounds_that_name_another_method": (
        """class W:
    pub n: int32 = 1
    pub fn add(self, x: int32) -> int32:
        return self.n + x
protocol Adds:
    fn add(self, x: int32) -> int32
fn f[T: Adds](a: T) -> int32:
    return a.add(4)
@derive(Addable)
class G[T]:
    pub v: T
    pub fn new(v: T):
        self.v = v
@derive(Addable)
class H[T: Comparable]:
    pub v: T
    pub g: G[T]
    pub fn new(v: T, g: G[T]):
        self.v = v
        self.g = g
fn main() -> None:
    print(W().add(2))
    print(f(W()))
    print(G(W()).v.n)
    let s = G({1})
    s.v.add(4)
    print(s.v)
    let gi = G(1)
    let h = H(1, gi)
    print((h + h).g.v)
    let a: Addable = G(1)
    print(a is None)
""",
        "3\n5\n1\n{1, 4}\n2\nfalse\n",
    ),
    "methods_of_the_built_in_types": (
        """fn add2[T: Addable](a: T, b: T) -> T:
    let r = a + b
    r += b
    return r
fn main() -> None:
    print(int8(5).add(int8(6)))
    print((5).subtract(7))
    print((2.0).divide(4.0))
    print(int64(3).multiply(int64(4)))
    print((5).negate())
    print(byte(200).add(byte(55)))
    print(complex(1.0, 2.0).add(complex(1.0, 1.0)))
    print(complex(1.0, 2.0).negate())
    let m: Matrix[float64] = m![1.0, 2.0]
    let i: Matrix[int32] = m![1, 2]
    print(m.add(m))
    print(m.divide(m))
    print(i.multiply(i))
    print(add2(m, m))
    print(add2(complex(1.0, 1.0), complex(2.0, 2.0)))
""",
        "11\n-2\n0.5\n12\n-5\n255\n2+3i\n-1-2i\n[2, 4]\n[1, 1]\n[1, 4]\n[3, 6]\n5+5i\n",
    ),
    "expressions_that_hold_an_operator": (
        """class M:
    pub c: int64 = 1
    pub fn add(self, other: M) -> M:
        return M()
fn main() -> None:
    let f = lambda a: M, b: M => a + b
    print(f(M(), M()).c)
    print(`{(M() + M()).c}`)
    let o: Option[M] = M() + M()
    print(o is None)
    print((true ? M() + M() : M()).c)
    const c = M()
    print((c + c).c)
    print(c.add(c).c)
    const k = 4
    print(k.add(3))
    for x in [M()]:
        x += x
        print(x.c)
    let g: Union[M, int32] = M()
    match g:
        m: M => print((m + m).c)
        _ => print('n')
    let (p, q) = (M(), M())
    print((p + q).c)
    let xs = [1, 2] |> transform(lambda x: int32 => M() + M()) |> to_list
    match xs:
        Ok(l) => print(l.len())
        _ => print('err')
""",
        "1\n1\nfalse\n1\n1\n1\n7\n1\n1\n1\n2\n",
    ),
    "comptime": (
        """@derive(Addable)
record V:
    x: int32
    y: float64
class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M:
        return M(self.c + other.c)
fn total[T: Addable](a: T, b: T) -> T:
    return a + b
fn go() -> int64:
    return total(M(1), M(2)).c + int64(total(4, 5))
fn rec() -> V:
    let v = V { x: 1, y: 2.0 }
    return v + total(v, v)
const A = comptime go()
const B = comptime rec()
fn main() -> None:
    print(A)
    print(B)
""",
        "12\nV { x: 3, y: 6 }\n",
    ),
    "generic_classes": (
        """class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M:
        return M(self.c + other.c)
class Acc[T: Addable]:
    pub t: T
    pub fn new(t: T):
        self.t = t
    pub fn put(self, x: T) -> None:
        self.t += x
        let u = self.t + x
        self.t := u
    pub fn ref(self) -> Acc[T]:
        return self
fn main() -> None:
    let a = Acc(M(1))
    a.put(M(2))
    a.ref().t += M(5)
    print(a.t.c)
    let b = Acc(1.5)
    b.put(2.0)
    b.ref().t += 1.0
    print(b.t)
""",
        "10\n6.5\n",
    ),
    "complex_and_matrix_values": (
        """@derive(Addable, Subtractable)
record P:
    c: complex
    m: Matrix[int32]
fn f() -> P:
    return P { c: complex(1.0, 1.0), m: m![1, 2] }
fn dbl[T: Addable](a: T) -> T:
    return a + a
fn neg[T: Negatable](a: T) -> T:
    return -(-a) 
fn main() -> None:
    print(f() + f())
    print(dbl(f()) + f() - f())
    let p = f()
    for i in 0..3:
        p += p + f()
    print(p)
    print(dbl(dbl(complex(1.0, 2.0))))
    print(neg(complex(1.0, 2.0)))
    print(complex(1.0, 2.0).add(complex(1.0, 2.0)).negate().multiply(complex(0.0, 1.0)))
    print(dbl(m![1, 2]).add(m![1, 1]).add(m![1, 1]))
""",
        "P { c: 2+2i, m: [2, 4] }\nP { c: 2+2i, m: [2, 4] }\nP { c: 15+15i, m: [15, 30] }\n4+8i\n1+2i\n4-2i\n[4, 6]\n",
    ),
    "effects_and_a_held_field": (
        """effect Log:
    fn log(x: int64) -> None:
        ...
class M:
    pub c: int64 = 1
    pub fn add(self, other: M) -> M & {Log}:
        perform Log.log(other.c)
        return M()
class H:
    pub m: M = M()
fn work() -> int64 & {Log}:
    let h = H()
    let hs = [h]
    hs.get(0).m += M() + M()
    return h.m.c
fn main() -> None:
    let r = handle work():
        effect Log.log(x):
            print(x)
            return resume None
    print(r)
""",
        "1\n1\n1\n",
    ),
    "generators": (
        """class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M:
        return M(self.c + other.c)
class Hold:
    pub m: M = M(1)
fn run(n: int32) -> Iterator[M]:
    let m = M(1)
    let hs = [Hold()]
    for i in 0..n:
        m += M(1)
        hs.get(0).m += m
        yield hs.get(0).m + m
fn show() -> Result[None, PipelineError]:
    for x in run(3):
        print(x.c)
    return Ok(None)
fn main() -> None:
    print(show())
""",
        "5\n9\n14\nOk(None)\n",
    ),
}
TRAPS = {
    "contract": (
        """class M:
    pub c: int64
    pub fn new(c: int64):
        self.c = c
    pub fn add(self, other: M) -> M:
        requires other.c > 0
        ensures result.c > self.c
        return M(self.c + other.c)
fn main() -> None:
    print((M(1) + M(2)).c)
    print((M(1) + M(0)).c)
""",
        "requires other.c > 0",
    ),
    "refined_field_of_a_class": (
        """type Small = int32 where value < 10
@derive(Addable)
class P:
    pub s: Small = 6
fn main() -> None:
    let p = P()
    let q = p + p
    print(q.s)
""",
        "Small requires value < 10",
    ),
    "refined_field_of_a_record": (
        """type Small = int32 where value < 10
@derive(Addable)
record P:
    s: Small
fn main() -> None:
    let p = P { s: 6 }
    print(p + p)
""",
        "Small requires value < 10",
    ),
    "invariant": (
        """@derive(Addable)
record R[T]:
    s: T
    n: int32
    invariant n < 10
fn dbl[T: Addable](a: T) -> T:
    return a + a
fn main() -> None:
    let p = R[string] { s: 'a', n: 3 }
    print(p)
    let q = R[int32] { s: 1, n: 3 }
    print(dbl(q))
    print(dbl(dbl(q)))
""",
        "invariant n < 10",
    ),
    "byte": (
        """fn main() -> None:
    print(byte(200).add(byte(100)))
""",
        "",
    ),
    "int8": (
        """fn dbl[T: Addable](a: T) -> T:
    return a + a
fn main() -> None:
    print(dbl(int8(100)))
""",
        "",
    ),
    "negation": (
        """fn neg[T: Negatable](a: T) -> T:
    return -a
fn main() -> None:
    print(neg(5))
    print(neg(-128 + 0))
    let a: int8 = -128
    print(neg(a))
""",
        "",
    ),
    "shapes": (
        """fn neg[T: Multipliable](a: T, b: T) -> T:
    return a * b
fn main() -> None:
    let a: Matrix[int32] = m![1, 2]
    let b: Matrix[int32] = m![1, 2, 3]
    print(neg(a, a))
    print(neg(a, b))
""",
        "do not fit together",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_programs(tmp_path: Path, name: str) -> None:
    run_with_asan(tmp_path, *PROGRAMS[name])


@pytest.mark.parametrize("name", TRAPS)
def test_a_result_that_is_not_valid_stops_the_program(tmp_path: Path, name: str) -> None:
    source, message = TRAPS[name]
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode != 0
    assert message in result.stderr


def test_a_large_field_in_a_shared_cell_has_the_operations(tmp_path: Path) -> None:
    names = [f"f{index}" for index in range(18)]
    source = f"""@derive(Addable, Subtractable, Negatable, Comparable)
record Fees:
{chr(10).join(f"    {name}: int64" for name in names)}
@derive(Addable, Subtractable, Negatable, Comparable)
record Money:
    cents: int64
    fees: Fees
    more: Fees
fn total[T: Addable](items: list[T], start: T) -> T:
    let sum = start
    for item in items:
        sum += item
    return sum
fn fees(n: int64) -> Fees:
    return Fees {{ {", ".join(f"{name}: n" for name in names)} }}
fn money(n: int64) -> Money:
    return Money {{ cents: n, fees: fees(n), more: fees(n * 2) }}
fn main() -> None:
    let a = money(5) + money(7) - money(1)
    print(a.fees.f3)
    print((-a).more.f17)
    print(total([money(1), money(2)], money(0)).more.f0)
    print(a > money(10) and a <= money(11))
    print(a == money(11))
"""
    run_with_asan(tmp_path, source, "11\n-22\n6\ntrue\ntrue\n")
