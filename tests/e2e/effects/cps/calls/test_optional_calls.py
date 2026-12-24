"""Calls behind `?.` of a method that performs."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


# docs/examples/04-expert/20f-effect-places.sl: the Option tells whether a method that returns None ran.
def test_an_optional_call_of_a_method_without_a_value_tells_that_it_ran(tmp_path: Path) -> None:
    source = """effect Num:
    fn num(k: int32) -> int32:
        ...
class T:
    fn show(self, k: int32) -> None & {Num}:
        print(perform Num.num(k))
fn show(t: Option[T]) -> Option[None] & {Num}:
    return t?.show(3)
fn body(t: Option[T]) -> None & {Num}:
    let x = t?.show(1)
    print(x is None)
    let y: Option[None] = t?.show(perform Num.num(2))
    print(y is None ? 'none' : 'some')
    print(show(t) is None)
fn main() -> None:
    handle body(T()):
        effect Num.num(k) => resume k * 10
    handle body(None):
        effect Num.num(k) => resume k * 10
"""
    run_with_asan(tmp_path, source, "10\nfalse\n200\nsome\n30\nfalse\ntrue\nnone\ntrue\n")
