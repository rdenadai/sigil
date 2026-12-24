"""Ranges inside an `Option`, as in 02-intermediate/09-ranges.sl."""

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
