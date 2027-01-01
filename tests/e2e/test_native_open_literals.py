"""Values of empty literals: docs/examples/02-intermediate/08h-empty-literals.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_empty_arms(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let wide: int64 = 5
    for n in [1, 2, 3]:
        let texts = match n:
            1 => []
            2 => [`a{n}`]
            _ => [`b{n}`, 'c']
        texts.append('end')
        print(texts)
        let counts = n == 1 ? {} : {`k{n}`: [`v{n}`]}
        counts.set('new', [])
        print(counts)
        let unique = n == 1 ? {`u{n}`} : {}
        unique.add('x')
        print(len(unique))
        let mixed = match n:
            1 => []
            2 => [1]
            _ => [wide]
        print(mixed)
        let pair = n == 1 ? (n, []) : (n, [[`p{n}`], []])
        print(pair)
""",
        "[end]\n{new: []}\n2\n[]\n(1, [])\n"
        "[a2, end]\n{k2: [v2], new: []}\n1\n[1]\n(2, [[p2], []])\n"
        "[b3, c, end]\n{k3: [v3], new: []}\n1\n[5]\n(3, [[p3], []])\n",
    )


def test_none_arms(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record P:
    name: string
fn main() -> None:
    for n in [1, 2, 3]:
        let text = match n:
            1 => None
            2 => `s{n}`
            _ => 't'
        print(text ?? 'none')
        let either = match n:
            1 => None
            2 => 7
            _ => `u{n}`
        match either:
            None => print('none')
            v: int32 => print(v)
            v: string => print(v)
        let point = n == 1 ? None : P { name: `p{n}` }
        match point:
            None => print('none')
            v: P => print(v.name)
        let deep = n == 1 ? None : n == 2 ? [] : [`d{n}`]
        print(deep ?? ['none'])
        print((n == 1 ? None : []) ?? [`e{n}`])
""",
        "none\nnone\nnone\n[none]\n[e1]\ns2\n7\np2\n[]\n[]\nt\nu3\np3\n[d3]\n[]\n",
    )


def test_empty_literals_in_generic_and_inherited_code(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class Base[T]:
    item: T
    fn new(item: T):
        self.item = item
    fn some(n: int32) -> list[T]:
        let found = n == 1 ? [] : [self.item]
        return found
class Child(Base[string]):
    fn new(item: string):
        super(item)
    fn own(n: int32) -> list[string]:
        let found = match n:
            1 => []
            _ => self.some(n)
        return found
fn pick[A](a: A, b: A) -> A:
    return b
fn body() -> list[string] & {Ask}:
    let key = perform Ask.ask()
    let found = match key:
        5 => [`k{key}`]
        _ => []
    return found
async fn later(n: int32) -> int64:
    let found = n == 1 ? [] : [`x{n}`]
    return found.len()
async fn main() -> None:
    let child = Child(`v{1}`)
    print(child.some(1))
    print(child.some(2))
    print(child.own(1))
    print(child.own(2))
    print(pick([`a{1}`], []))
    print(pick((1, []), (2, [`b{2}`])))
    let asked: list[string] = handle body():
        effect Ask.ask() => resume 5
    print(asked)
    print(await later(1))
    print(await later(2))
    let make = lambda n: int32 => n == 1 ? [] : [n]
    print(make(1))
    print(make(2))
""",
        "[]\n[v1]\n[]\n[v1]\n[]\n(2, [b2])\n[k5]\n0\n1\n[]\n[2]\n",
    )


def test_empty_literals_beside_others(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let rows = [[], [`r{1}`], []]
    print(rows)
    print([{}, {`k{1}`: 1}])
    print({'a': [], 'b': [`m{1}`]})
    print([[`s{1}`], ...[[]]])
    print([...[], `t{1}`])
    print(rows.get(1) == [])
    print([] == rows.get(0))
    for row in rows:
        row.append('z')
    print(rows)
""",
        "[[], [r1], []]\n[{}, {k1: 1}]\n{a: [], b: [m1]}\n[[s1], []]\n[t1]\nfalse\ntrue\n[[z], [r1, z], [z]]\n",
    )


def test_empty_arguments_in_any_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn pick[A](a: A, b: A) -> A:
    return b
record R[A]:
    a: A
    b: A
fn conv[K, V](a: map[K, V], b: map[K, V]) -> map[K, V]:
    return a
fn main() -> None:
    let n = 2
    print(pick({}, {1}))
    print(pick({1}, {}))
    print(pick((1, {}), (2, {3})))
    print(pick((2, {3}), (1, {})))
    print(pick([n == 1 ? [] : [], []], [[1]]))
    print(pick([[1]], [n == 1 ? [] : []]))
    print((n == 3 ? [({2}, [])] : None) ?? [({}, [1])])
    print((n == 3 ? [({}, [1])] : None) ?? [({2}, [])])
    print(pick({'a': 1}, {}))
    print(pick({}, {'a': 1}))
    let r = R { a: {}, b: {1: 2} }
    print(r.a)
    let q = R { a: {1: 2}, b: {} }
    print(q.b)
    print(conv({}, {'a': 1}))
    print(conv({'a': 1}, {}))
    print(pick(n == 1 ? {'a': 1} : {}, {}))
    print(pick(n == 1 ? {} : {}, {'a': 1}))
    let o: Option[map[string, int32]] = None
    print(conv({'a': 1}, o ?? {}))
    print(conv(o ?? {}, {}))
    print(conv((n == 1 ? None : {}) ?? {}, {'b': 1}))
""",
        "{1}\n{}\n(2, {3})\n(1, {})\n[[1]]\n[[]]\n[({}, [1])]\n[({2}, [])]\n{}\n{a: 1}\n{}\n{}\n{}\n{a: 1}\n{}\n{a: 1}\n{a: 1}\n{}\n{}\n",
    )


def test_none_arm_beside_an_option(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    for n in [1, 2, 3]:
        let x: Option[int32] = 4
        let a = match n:
            1 => 'a'
            2 => x
            _ => None
        match a:
            v: Option[int32] => print(v ?? 0)
            v: string => print(v)
        let b = match n:
            1 => None
            2 => 'a'
            _ => x
        match b:
            v: Option[int32] => print(v ?? 0)
            v: string => print(v)
""",
        "a\n0\n4\na\n0\n4\n",
    )


def test_declared_literals_with_arms(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record R:
    a: list[list[int32]]
fn f(a: list[list[int64]]) -> list[list[int64]]:
    return a
fn main() -> None:
    let n = 2
    let o: Option[list[int32]] = None
    let p: list[list[int32]] = [n == 3 ? [6] : []]
    let q: list[list[int32]] = [n == 3 ? [] : [6]]
    let u: list[list[int32]] = [o ?? [], (n == 2 ? None : [1]) ?? []]
    let w: map[string, list[int32]] = {'a': n == 2 ? [] : [1]}
    let t: tuple[list[int32], int32] = (n == 2 ? [] : [], 1)
    let m: list[Option[list[int32]]] = [n == 2 ? None : []]
    let k: list[list[int64]] = [n == 2 ? [] : [1]]
    print(p)
    print(q)
    print(u)
    print(w)
    print(t)
    print(m.len())
    print(k)
""",
        "[[]]\n[[6]]\n[[], []]\n{a: []}\n([], 1)\n1\n[[]]\n",
    )


def test_empty_fields_of_generic_records(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record G[T]:
    v: list[T]
record Q[T]:
    xs: list[G[T]]
    v: T
record Two[A, B]:
    a: list[A]
    b: map[string, B]
fn pick[A](a: A, b: A) -> A:
    return a
fn main() -> None:
    let n = 1
    let q = Q { v: 1, xs: [] }
    print(q.v)
    let q2 = Q { xs: [G { v: [] }], v: `s{n}` }
    print(q2.xs.get(0).v)
    let w = [Two { a: [], b: {} }, Two { a: [1], b: {} }, Two { a: [], b: {'k': `w{n}`} }]
    print(w.get(0).b)
    print(w.get(2).b)
    let g = n == 1 ? G { v: [] } : G { v: [`a{n}`] }
    print(g.v)
    let g2 = n == 1 ? G { v: [`a{n}`] } : G { v: [] }
    print(g2.v)
    let h = match n:
        1 => Two { a: [], b: {'x': `b{n}`} }
        _ => Two { a: [1], b: {} }
    print(h.a)
    print(h.b)
    let l = [G { v: [] }, G { v: [2.5] }]
    print(l.get(0).v)
    let p = pick(G { v: [] }, G { v: [`p{n}`] })
    print(p.v)
    let r = (n == 2 ? None : G { v: [] }) ?? G { v: [`o{n}`] }
    print(r.v)
    print(G { v: [] } == G { v: [1] })
    let m: map[string, G[int64]] = {'a': G { v: [] }}
    print(m.get('a', G { v: [1] }).v)
    let nn = n == 1 ? Q { xs: [], v: [] } : Q { xs: [], v: [`z{n}`] }
    print(nn.v)
""",
        "1\n[]\n{}\n{k: w1}\n[]\n[a1]\n[]\n{x: b1}\n[]\n[]\n[]\nfalse\n[]\n[]\n",
    )


def test_the_order_of_arms_and_elements_does_not_matter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Base:
    x: int32 = 0
    fn name(self) -> string:
        return `base{1}`
class Derived(Base):
    y: int32 = 0
    override fn name(self) -> string:
        return `derived{1}`
fn shapes() -> None:
    for v in [`a{1}`, Derived(), Base()]:
        match v:
            b: Base => print(b.name())
            s: string => print(s)
fn some() -> Option[int32]:
    return 4
fn main() -> None:
    let w: int64 = 7
    let n = 2
    let a = ['a', 5, w]
    let b = [w, 'a', 5]
    let c = [5, w, 'a']
    print(a == b)
    print(b == [w, 'a', 5])
    print(c.len())
    for v in a:
        match v:
            i: int64 => print(`i{i}`)
            s: string => print(s)
    let x = some()
    let d = ['s', None, x]
    let e = [None, 's', x]
    let f = [x, None, 's']
    print(d.len() + e.len() + f.len())
    for v in d:
        match v:
            i: Option[int32] => print(i ?? 0)
            s: string => print(s)
    let g = match n:
        1 => 'a'
        2 => 5
        _ => w
    print(g is int64)
    let h: list[Union[int32, int64, string]] = ['a', 5, w]
    print(h.get(1) is int32)
    let k = {'a': 5, 'b': 's', 'c': w}
    print(k.get('a', 0) is int64)
    let t = n == 1 ? 'a' : n == 2 ? 5 : w
    print(t is int64)
    let o = [some(), 's', 5]
    print(o.len())
    shapes()
""",
        "false\ntrue\n3\na\ni5\ni7\n9\ns\n0\n4\ntrue\ntrue\ntrue\ntrue\n3\na1\nderived1\nbase1\n",
    )


def test_a_spread_of_a_choice_builds_its_list_with_the_joined_type(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
fn show(values: list[Union[int32, string]]) -> None:
    for each in values:
        match each:
            n: int32 => print(n)
            s: string => print(s)

fn build(n: int32) -> None:
    let word = `w{n}`
    show([...(n == 1 ? [1] : [word]), 'k'])
    let declared: list[Union[int32, string]] = [...(n == 1 ? [1, 2] : n == 2 ? [word] : []), 'k']
    show(declared)
    show([...(n == 2 ? [word] : []), 4])
    let parts = [...(n == 3 ? [word] : n == 1 ? [] : [2]), 5]
    show(parts)
    let some: list[Option[int64]] = [...(n == 2 ? [7] : [None]), 5]
    print(some.get(0) ?? -1)

fn main() -> None:
    for n in range(1, 4):
        build(n)
    let big: int64 = 9007199254740993
    let half: float64 = 0.5
    for each in ['x', big, half]:
        match each:
            i: int64 => print(i)
            f: float64 => print(f)
            s: string => print(s)
""",
        "1\nk\n1\n2\nk\n4\n5\n-1\nw2\nk\nw2\nk\nw2\n4\n2\n5\n7\nw3\nk\nk\n4\nw3\n5\n-1\nx\n9007199254740993\n0.5\n",
    )


def test_arms_and_elements_take_the_declared_type_of_the_whole_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
fn pick(n: int32) -> list[Option[string]]:
    return n == 1 ? [None] : [`s{n}`]

fn main() -> None:
    for n in range(1, 3):
        let word = `w{n}`
        let declared: list[Option[string]] = n == 1 ? [None] : [word]
        print(declared.get(0) ?? 'none')
        print(pick(n).get(0) ?? 'none')
        let table: map[string, Option[string]] = n == 1 ? {'a': None} : {'a': word}
        print(table.get('a', 'b') ?? 'none')
        let spread: list[Option[string]] = [...(n == 1 ? (n == 1 ? [word] : [None]) : []), None]
        print(spread.len())
        let wide: int64 = 7
        let mixed = [...[2.5, wide], 'k']
        let choice = [...(n == 1 ? ['s'] : [2.5, wide])]
        for each in [...mixed, ...choice]:
            match each:
                f: float32 => print(f)
                s: string => print(s)
        let f: float32 = 0.5
        let c: list[Union[float32, string]] = n == 1 ? [word] : [f, wide]
        print(c.len())
""",
        "none\nnone\nnone\n2\n2.5\n7\nk\ns\n1\nw2\ns2\nw2\n1\n2.5\n7\nk\n2.5\n7\n2\n",
    )


def test_a_spread_of_a_variable_joins_a_union(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
class K:
    pub n: int32 = 1

fn main() -> None:
    let ints: list[int32] = [1, 2]
    let f: float32 = 0.5
    let of: Option[float32] = f
    let words = [`a{1}`, `b{2}`]
    let ks = [K()]
    let mixed = [...words, 4]
    for each in mixed:
        match each:
            n: int32 => print(n)
            s: string => print(s)
    let o: list[Option[float32]] = [...ints, of]
    print(o.get(0) ?? 9.0)
    let both = [...ks, ...words, true]
    ks.get(0).n := 7
    for each in both:
        match each:
            k: K => print(k.n)
            s: string => print(s)
            b: bool => print(b)
    let u: list[Union[float32, string]] = [...ints, f, 'x']
    print(u.len())
    let li: list[list[int32]] = [[1]]
    let lf: Option[list[float32]] = [f]
    let v: list[Option[list[float32]]] = [...li, lf]
    print(v)
    let w = [...li, lf]
    print(w.len())
""",
        "a1\nb2\n4\n1\n7\na1\nb2\ntrue\n4\n[[1], [0.5]]\n2\n",
    )


def test_numeric_list_joins_before_union_storage(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let wide: int64 = 7
    let f: float32 = 0.5
    let first: list[Union[float32, string]] = [wide, f]
    let last: list[Union[float32, string]] = [f, wide]
    for value in [...first, ...last]:
        match value:
            n: float32 => print(n)
            s: string => print(s)
""",
        "7\n0.5\n0.5\n7\n",
    )
