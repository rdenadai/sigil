"""Ownership of a string in a union that has a complex number in another of its members."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_each_receiver_of_a_union_releases_its_string(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/15e-union-members.sl
    run_with_asan(
        tmp_path,
        """fn mk(n: int32) -> string:
    return `a{n}`
class H:
    pub u: Union[string, tuple[complex, int32]] = `h{1}`
class H2:
    pub u: Union[string, tuple[complex, int32]]
    fn new(u: Union[string, tuple[complex, int32]]):
        self.u = u
record RR:
    u: Union[string, tuple[complex, int32]]
fn sh(u: Union[string, tuple[complex, int32]]) -> string:
    return match u:
        s: string => s
        _ => 'tuple'
fn ret() -> Union[string, tuple[complex, int32]]:
    return `r{1}`
fn ret2() -> Union[string, tuple[complex, int32]]:
    return (1i, 2)
fn go_f1(n: int32) -> None:
    let h = H()
fn go_a1(n: int32) -> None:
    let h = H()
    h.u := ret()
fn go_a2(n: int32) -> None:
    let h = H2((1i, 1))
    h.u := ret()
fn go_a3(n: int32) -> None:
    let h = H2((1i, 1))
    h.u := mk(2)
fn go_a4(n: int32) -> None:
    let h = H2(ret())
fn go_l1(n: int32) -> None:
    let u: Union[string, tuple[complex, int32]] = ret()
fn go_l2(n: int32) -> None:
    let u: Union[string, tuple[complex, int32]] = mk(1)
fn go_l3(n: int32) -> None:
    let u: Union[string, tuple[complex, int32]] = (1i, 2)
    u := mk(1)
fn go_l4(n: int32) -> None:
    let u: Union[string, tuple[complex, int32]] = (1i, 2)
    u := ret()
fn go_p1(n: int32) -> None:
    print(sh(ret()))
fn go_p2(n: int32) -> None:
    print(sh(mk(1)))
fn go_r1(n: int32) -> None:
    let r = RR { u: mk(1) }
fn go_r2(n: int32) -> None:
    let r = RR { u: ret() }
fn go_o1(n: int32) -> None:
    let o: Option[Union[string, tuple[complex, int32]]] = mk(1)
fn go_o2(n: int32) -> None:
    let o: Option[Union[string, tuple[complex, int32]]] = ret()
fn go_o3(n: int32) -> None:
    let o: Option[Union[string, tuple[complex, int32]]] = None
    o := mk(1)
fn go_rs(n: int32) -> None:
    let r: Result[Union[string, tuple[complex, int32]], string] = Ok(mk(1))
fn go_rs2(n: int32) -> None:
    let r: Result[Union[string, tuple[complex, int32]], string] = Ok(ret())
fn go_d1(n: int32) -> None:
    ret()
fn go_t1(n: int32) -> None:
    let t: tuple[Union[string, tuple[complex, int32]], ...] = (mk(1), (1i, 2), 'q')
    print(1)
fn go_t2(n: int32) -> None:
    let t: tuple[Union[string, tuple[complex, int32]], ...] = (ret(), 'q')
    print(1)
fn go_t3(n: int32) -> None:
    let t: tuple[Union[string, tuple[complex, int32]], int32] = (ret(), 1)
    print(1)
fn go_t4(n: int32) -> None:
    let t: tuple[Union[string, tuple[complex, int32]], int32] = (mk(1), 1)
    print(1)
fn go_q1(n: int32) -> None:
    let t: tuple[tuple[complex, string], ...] = ((1i, mk(1)), (2i, mk(2)), (3i, mk(3)))
    let (a, ...rest) = t
fn go_q2(n: int32) -> None:
    let t: tuple[tuple[complex, string], ...] = ((1i, mk(1)), (2i, mk(2)), (3i, mk(3)))
    match t:
        (b, ...r) => print(1)
fn go_q3(n: int32) -> None:
    let t: tuple[tuple[complex, string], ...] = ((1i, mk(1)), (2i, mk(2)), (3i, mk(3)))
    match t:
        (b, ..._) => print(1)
fn go_q4(n: int32) -> None:
    let t: tuple[tuple[complex, string], ...] = ((1i, mk(1)), (2i, mk(2)), (3i, mk(3)))
fn go_q5(n: int32) -> None:
    let t: tuple[tuple[complex, string], ...] = ((1i, mk(1)), (2i, mk(2)), (3i, mk(3)))
    let (_, ...q) = t
fn go_q6(n: int32) -> None:
    let t: tuple[tuple[complex, string], ...] = ((1i, mk(1)), (2i, mk(2)))
    let r = match t:
        ((c, s), ...r) => s
    print(r)
fn go_x1(n: int32) -> None:
    let s = mk(1)
    let u: Union[string, tuple[complex, int32]] = s
    u := s
    let h = H2(s)
    h.u := s
    print(s)
    let r = RR { u: s }
    let o: Option[Union[string, tuple[complex, int32]]] = s
    let t: tuple[Union[string, tuple[complex, int32]], ...] = (s, s)
    let v: tuple[Union[string, tuple[complex, int32]], int32] = (s, 1)
    print(sh(u))
fn go_x2(n: int32) -> None:
    let k = 1 == 1
    let u: Union[string, tuple[complex, int32]] = k ? mk(1) : 'b'
    u := k ? mk(1) : mk(2)
    let h = H2(k ? mk(1) : 'c')
    h.u := k ? mk(1) : 'c'
fn go_x3(n: int32) -> None:
    let o: Option[string] = mk(1)
    let u: Union[string, tuple[complex, int32]] = o ?? 'b'
    u := o ?? 'k'
    let h = H2(o ?? 'c')
    h.u := o ?? 'c'
fn go_x4(n: int32) -> None:
    let l = [mk(1)]
    let u: Union[string, tuple[complex, int32]] = l.get(0)
    u := l.get(0)
    let h = H2(l.get(0))
    h.u := l.get(0)
fn go_x5(n: int32) -> None:
    let z = (1i, 3)
    let u: Union[string, tuple[complex, int32]] = z
    u := z
    let h = H2(z)
    h.u := z
    h.u := u
    u := h.u
fn main() -> None:
    for i in 0..2:
        go_f1(i)
        go_a1(i)
        go_a2(i)
        go_a3(i)
        go_a4(i)
        go_l1(i)
        go_l2(i)
        go_l3(i)
        go_l4(i)
        go_p1(i)
        go_p2(i)
        go_r1(i)
        go_r2(i)
        go_o1(i)
        go_o2(i)
        go_o3(i)
        go_rs(i)
        go_rs2(i)
        go_d1(i)
        go_t1(i)
        go_t2(i)
        go_t3(i)
        go_t4(i)
        go_q1(i)
        go_q2(i)
        go_q3(i)
        go_q4(i)
        go_q5(i)
        go_q6(i)
        go_x1(i)
        go_x2(i)
        go_x3(i)
        go_x4(i)
        go_x5(i)
""",
        """r1
a1
1
1
1
1
1
1
a1
a1
a1
"""
        * 2,
    )


def test_rest_of_a_tuple_with_complex_parts_releases_its_strings(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/15f-union-patterns.sl
    run_with_asan(
        tmp_path,
        """fn mk(n: int32) -> string:
    return `a{n}`
class H:
    pub u: Union[string, tuple[complex, int32]] = `h{1}`
class H2:
    pub u: Union[string, tuple[complex, int32]]
    fn new(u: Union[string, tuple[complex, int32]]):
        self.u = u
record RR:
    u: Union[string, tuple[complex, int32]]
fn sh(u: Union[string, tuple[complex, int32]]) -> string:
    return match u:
        s: string => s
        _ => 'tuple'
fn ret() -> Union[string, tuple[complex, int32]]:
    return `r{1}`
fn ret2() -> Union[string, tuple[complex, int32]]:
    return (1i, 2)
fn tt(n: int32) -> tuple[tuple[complex, string], ...]:
    return ((1i, mk(1)), (2i, mk(2)), (3i, mk(3)))
fn second(t: tuple[tuple[complex, string], ...]) -> Option[tuple[tuple[complex, string], ...]]:
    return match t:
        (a, ...r) => r
fn tk(t: tuple[Union[string, tuple[complex, int32]], ...]) -> None:
    let (a, ...b) = t
    print(sh(a))
fn tr1(n: int32) -> tuple[Union[string, tuple[complex, int32]], ...]:
    return (mk(1), 'b', (1i, 2))
class HT:
    pub t: tuple[Union[string, tuple[complex, int32]], ...]
    pub w: tuple[tuple[complex, string], ...] = ((1i, `a{1}`), (2i, 'b'))
    fn new(t: tuple[Union[string, tuple[complex, int32]], ...]):
        self.t = t
fn go_w1(n: int32) -> None:
    let (...rest,) = tt(n)
    print(1)
fn go_w2(n: int32) -> None:
    let (...rest,) = tt(n)
    let (z, ...rr) = rest
    print(1)
fn go_w3(n: int32) -> None:
    match tt(n):
        (...r,) => print(1)
fn go_w4(n: int32) -> None:
    let t = tt(n)
    let (...rest,) = t
    let (z, ...rr) = rest
    print(1)
fn go_w5(n: int32) -> None:
    let t = tt(n)
    match t:
        (...r,) => print(1)
fn go_w6(n: int32) -> None:
    let r = match tt(n):
        (...r,) => r
    print(1)
fn go_w7(n: int32) -> None:
    let (a, b, ...r) = ((1i, mk(1)), (2i, mk(2)), (1i, mk(3)), 4)
    print(1)
fn go_w8(n: int32) -> None:
    let t: tuple[Union[string, tuple[complex, int32]], ...] = (`x{n}`, 'b')
    print(1)
fn go_w9(n: int32) -> None:
    let q: tuple[tuple[Union[string, tuple[complex, int32]], ...], int32] = ((mk(1), mk(2)), 1)
    print(1)
fn go_w10(n: int32) -> None:
    tk((mk(1), 'b', (1i, 2)))
    print(1)
fn go_w11(n: int32) -> None:
    let o: Option[tuple[Union[string, tuple[complex, int32]], ...]] = (mk(1), 'b')
    print(1)
fn go_w12(n: int32) -> None:
    let r = tr1(n)
    print(1)
fn go_w13(n: int32) -> None:
    let h = HT((mk(1), 'k'))
    h.t := (mk(2), 'k')
    h.w := tt(n)
    let (a, ...b) = h.w
    print(1)
fn go_w14(n: int32) -> None:
    let s = mk(3)
    let t: tuple[Union[string, tuple[complex, int32]], ...] = (s, s, ret())
    let (a, ...b) = t
    print(sh(a))
fn main() -> None:
    for i in 0..2:
        go_w1(i)
        go_w2(i)
        go_w3(i)
        go_w4(i)
        go_w5(i)
        go_w6(i)
        go_w7(i)
        go_w8(i)
        go_w9(i)
        go_w10(i)
        go_w11(i)
        go_w12(i)
        go_w13(i)
        go_w14(i)
""",
        """1
1
1
1
1
1
1
1
1
a1
1
1
1
1
a3
"""
        * 2,
    )
