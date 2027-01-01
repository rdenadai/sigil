"""Ranges inside an `Option`, and their equality, as in 02-intermediate/09-ranges.sl."""

from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP


def test_an_optional_range_is_retained_and_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn pick(yes: bool) -> Option[range[int32]]:
    if yes:
        return 1..4
    return None
fn main() -> None:
    let o: Option[range[int32]] = None
    print(o is None)
    o := 0..3
    print(o is None)
    match o:
        r: range[int32] => print('range')
        None => print('missing')
    let p = o
    o := None
    print(p is None)
    print(pick(true) is None)
    print(pick(false) is None)
    let xs = [pick(true), pick(false)]
    print(xs.len())
""",
        "true\nfalse\nrange\nfalse\nfalse\ntrue\n2\n",
    )


def test_ranges_compare_by_content(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record H:
    r: range[int32]
    n: int32
fn same[T: Equatable](a: T, b: T) -> bool:
    return a == b
fn key[T: Hashable](a: T) -> int64:
    return a.hash()
fn mk(n: int64) -> range[int64]:
    return range(n)
fn main() -> None:
    print((0..3) == (0..3))
    print((0..3) != (0..3))
    print((0..3) == (0..=2))
    print((0..0) == (1..1))
    print(range(0, 9, 2) == range(0, 9, 3))
    print(range(3) == (0..3))
    let s = {0..3, 0..3, 0..=3}
    print(s.len())
    print(hash(0..3) == hash(0..3))
    print(hash(0..3) == hash(0..=3))
    print([0..3] == [0..3])
    print(mk(4) == mk(4))
    print(mk(4) == mk(5))
    print(hash(mk(4)) == hash(mk(4)))
    let m = {0..3: 'a'}
    print(m.get(0..3, 'z'))
    print(same(0..3, 0..3))
    print(key(mk(2)) == mk(2).hash())
    print((0..2).equals(0..2))
    let big: int64 = 4294967296
    print((big..big + 1) == (int64(0)..int64(1)))
    let o: Option[range[int32]] = 0..3
    let oo: Option[range[int32]] = 0..3
    print(o == oo)
    print((0..3) in s)
    let a = 0..3
    let b = 0..3
    print(a is b)
    print(a == b)
    print(H { r: 0..1, n: 1 } == H { r: 0..1, n: 1 })
    let i8 = int8(0)..int8(3)
    print(i8 == (int8(0)..int8(3)))
    let by = byte(0)..byte(200)
    print(by == (byte(0)..byte(200)))
    assert (0..3) == (0..3)
""",
        "true\nfalse\nfalse\nfalse\nfalse\ntrue\n2\ntrue\nfalse\ntrue\ntrue\nfalse\ntrue\na\ntrue\ntrue\ntrue\nfalse\ntrue\ntrue\nfalse\ntrue\ntrue\ntrue\ntrue\n",
    )
