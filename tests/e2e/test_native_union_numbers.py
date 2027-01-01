"""A union keeps the type of each number: docs/examples/03-advanced/15f-union-patterns.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_literals_keep_the_type_of_each_element(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(u: Union[int32, float64]) -> string:
    return match u:
        i: int32 => `i{i}`
        f: float64 => `f{f}`
fn ls(us: list[Union[int32, float64]]) -> string:
    let out = ''
    for u in us:
        out := `{out} {show(u)}`
    return out
fn one() -> int32:
    return 1
fn ret() -> list[Union[int32, float64]]:
    return [int32(1), 2.5]
record R:
    us: list[Union[int32, float64]]
fn va(m: map[string, Union[int32, float64]]) -> string:
    return show(m.get('a', 9.5))
fn main() -> None:
    let a: list[Union[int32, float64]] = [int32(1), 2.5]
    print(ls(a))
    let a2: list[Union[int32, float64]] = [2.5, one()]
    print(ls(a2))
    let a3: list[Union[int32, float64]] = [1, 2.5]
    print(ls(a3))
    print(ls([int32(1), 2.5]))
    print(ls([2.5, one(), 3]))
    print(ls(us=[2.5, one()]))
    print(ls(ret()))
    print(ls(R { us: [one(), 2.5] }.us))
    let m: map[string, Union[int32, float64]] = {'a': one(), 'b': 2.5}
    print(va(m))
    print(va({'a': one(), 'b': 2.5}))
    let ar: array[Union[int32, float64], 2] = ![one(), 2.5]
    for u in ar:
        print(show(u))
    let t: tuple[Union[int32, float64], Union[int32, float64]] = (one(), 2.5)
    let (t1, t2) = t
    print(show(t1))
    let tv: tuple[Union[int32, float64], ...] = (one(), 2.5)
    let nn: list[list[Union[int32, float64]]] = [[one()], [2.5]]
    print(ls(nn.get(0)))
    let nm: map[string, list[Union[int32, float64]]] = {'a': [one()], 'b': [2.5]}
    print(ls(nm.get('a', [])))
    let nt: list[tuple[int32, Union[int32, float64]]] = [(1, one()), (2, 2.5)]
    let (_, q) = nt.get(0)
    print(show(q))
    print(ls(a))
    let s: set[Union[int32, float64]] = {one(), 2.5}
    for u in s:
        print(show(u))
    let op: list[Option[Union[int32, float64]]] = [one(), 2.5, None]
    let ol: Option[list[Union[int32, float64]]] = [one(), 2.5]
    print(ls(ol ?? []))
    let sp: list[Union[int32, float64]] = [...[one()], 2.5]
    print(ls(sp))
""",
        " i1 f2.5\n f2.5 i1\n i1 f2.5\n i1 f2.5\n f2.5 i1 i3\n f2.5 i1\n i1 f2.5\n i1 f2.5\ni1\ni1\ni1\nf2.5\ni1\n i1\n i1\ni1\n i1 f2.5\ni1\nf2.5\n i1 f2.5\n i1 f2.5\n",
    )


def test_ternaries_keep_the_type_of_the_chosen_arm(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(u: Union[int32, float64]) -> string:
    return match u:
        i: int32 => `i{i}`
        f: float64 => `f{f}`
fn one() -> int32:
    return 1
fn r(n: int32) -> Union[int32, float64]:
    return n == 1 ? one() : 2.5
fn main() -> None:
    let n = 1
    let a: Union[int32, float64] = n == 1 ? one() : 2.5
    print(show(a))
    print(show(r(1)))
    print(show(n == 1 ? one() : 2.5))
    let b: list[Union[int32, float64]] = [n == 1 ? one() : 2.5]
    print(show(b.get(0)))
""",
        "i1\ni1\ni1\ni1\n",
    )


def test_ternaries_with_optional_and_managed_arms(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(u: Union[int32, string]) -> string:
    return match u:
        i: int32 => `i{i}`
        s: string => s
fn main() -> None:
    for n in [1, 2, 3]:
        let o: Option[Union[int32, float64]] = n == 1 ? int32(1) : 2.5
        let p: Option[Union[int32, float64]] = n == 1 ? None : n == 2 ? int32(1) : 2.5
        match p:
            None => print('none')
            i: int32 => print(`i{i}`)
            f: float64 => print(`f{f}`)
        let z: Union[string, list[int32]] = n == 1 ? `s{n}` : `t{n}`
        print(z is string)
        let q: Union[int32, list[string]] = n == 1 ? [`s{n}`] : []
        print(q is int32)
""",
        "none\ntrue\nfalse\ni1\ntrue\nfalse\nf2.5\ntrue\nfalse\n",
    )


def test_spread_literals_keep_the_type_of_each_element(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(us: list[Union[int32, float64]]) -> string:
    let out = ''
    for u in us:
        out := `{out}{u is int32 ? 'i' : 'f'}`
    return out
fn main() -> None:
    let a: int32 = 1
    for n in [1, 2]:
        let plain: list[Union[int32, float64]] = [...[a, 2.5], 3]
        print(show(plain))
        let chosen: list[Union[int32, float64]] = [...(n == 1 ? [a, 2.5] : [2.5, a, a]), 3]
        print(show(chosen))
        let missing: Option[list[Union[int32, float64]]] = None
        let fallback: list[Union[int32, float64]] = [...(missing ?? [a, 2.5]), 3]
        print(show(fallback))
        let nested: list[Union[int32, float64]] = [...[...[a, 2.5], 1], 3]
        print(show(nested))
        print(show([...[a, 2.5], 3]))
        let floats: list[float64] = [2.5]
        let widened: list[float64] = [...[a, 2.5], ...floats, 3]
        print(widened)
""",
        "ifi\nifi\nifi\nifii\nifi\n[1, 2.5, 2.5, 3]\nifi\nfiii\nifi\nifii\nifi\n[1, 2.5, 2.5, 3]\n",
    )


def test_spread_literals_take_the_joined_type(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(us: list[Union[int64, string]]) -> string:
    let out = ''
    for u in us:
        out := `{out}{u is int64 ? 'i' : 's'}`
    return out
fn main() -> None:
    let w: int64 = 5
    for n in [1, 2]:
        let y: list[Union[int64, string]] = [...[`s{n}`], w]
        print(show(y))
        let z = [w, ...[`s{n}`]]
        print(show(z))
        print(show([...[], w, ...[`s{n}`], ...[1]]))
        let o: list[Option[int32]] = [...[n], None, ...[None, 2]]
        for x in o:
            print(x ?? 0)
""",
        "si\nis\nisi\n1\n0\n0\n2\nsi\nis\nisi\n2\n0\n0\n2\n",
    )


def test_choice_of_numbers_that_enters_a_union(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn ol(n: int32) -> Option[int64]:
    return n > 5 ? 9 : None
fn main() -> None:
    let w: int64 = 9
    let f: float32 = 1.5
    let n = 1
    let a = [n == 1 ? w : f, `a{n}`]
    for v in a:
        match v:
            x: float32 => print(x)
            s: string => print(s)
    let b = n == 1 ? (n == 1 ? w : f) : `b{n}`
    print(b is float32)
    let c = match n:
        2 => `c{n}`
        _ => n == 1 ? w : 2.5
    print(c is float32)
    let d = [(n == 1 ? None : f) ?? 2.5, 'x']
    print(d.get(0) is float32)
    let e = [`a{n}`, w, f]
    print(e.get(1) is int64)
    let g: list[Union[int64, float32, string]] = [n == 1 ? w : f, `a{n}`]
    print(g.get(0) is int64)
    let h: list[Option[Union[float64, string]]] = [n == 1 ? w : f, None, `a{n}`]
    print(h.len())
    let i: list[Union[float32, string]] = [n == 1 ? w : f, `a{n}`]
    print(i.get(0) is float32)
    let k = match n:
        1 => 'q'
        _ => match n:
            2 => w
            _ => f
    print(k is string)
""",
        "9\na1\ntrue\ntrue\ntrue\ntrue\ntrue\n3\ntrue\ntrue\n",
    )


def test_integer_text_preserves_width_limits_and_unsigned_bytes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
        fn main() -> None:
            let narrow = int8('-128')
            let octet = byte('255')
            let smallest = int32('-2147483648')
            let greatest = int64('9223372036854775807')
            let negative = int64('-9223372036854775808')
            print(string(narrow))
            print(string(octet))
            print(string(smallest))
            print(`{greatest} {negative} {int64('0')}`)
        """,
        "-128\n255\n-2147483648\n9223372036854775807 -9223372036854775808 0\n",
        optimize=True,
    )
