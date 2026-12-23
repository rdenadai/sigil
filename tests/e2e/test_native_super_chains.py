"""Cooperative `super` and conversions to a base, as in docs/examples/02-intermediate/11d-c3-next-method-resolution.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_super_finds_a_method_past_the_first_base(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: the first base has no such method, and the second is generic.
    run_with_asan(
        tmp_path,
        """class C[T]:
    pub c: T
    fn new(c: T):
        self.c = c
    fn getc(self) -> T:
        return self.c
class A:
    pub a: int32 = 1
class D[X](A, C[list[X]]):
    fn new(c: list[X]):
        super(c=c)
    override fn getc(self) -> list[X]:
        let b: list[X] = super.getc()
        return [...b, ...b]
fn main() -> None:
    let c: C[list[string]] = D[string](['q'])
    print(c.getc())
""",
        "[q, q]\n",
    )
