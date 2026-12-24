"""A local function and a clause of a `handle` take the receiver with them when they call `super`."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `B` has two bases, so each `super` call follows the order of its class.
PROGRAM = """effect Ask:
    fn ask(k: int32) -> int32:
        ...

fn plain(k: int32) -> int32 & {Ask}:
    return perform Ask.ask(k)

fn said[Z](z: Z, n: int32) -> int32:
    print(z)
    return n

class A[X]:
    pub fn add(self, k: X) -> X:
        return k

    pub fn both[Y](self, k: X, y: Y) -> string:
        return `{k}/{y}`

class L[X](A[X]):
    pub override fn add(self, k: X) -> X:
        print('left')
        return super.add(k)

class R[X](A[X]):
    pub override fn add(self, k: X) -> X:
        print('right')
        return super.add(k)

class B[X](L[X], R[X]):
    pub override fn add(self, k: X) -> X:
        print('wrong')
        return k

    pub fn go(self, k: X) -> None:
        fn g() -> X:
            fn h() -> X:
                return super.add(k)
            return h()
        print(g())
        fn j() -> string:
            print(super.both(any(k, k), 1))
            return super.both(k, 1)
        print(j())

    pub fn h(self, k: X) -> None:
        let r = handle plain(1):
            effect Ask.ask(n) => resume said(super.add(k), n)
        print(r)
        fn inside() -> int32:
            return handle plain(2):
                effect Ask.ask(n) => resume said(super.both(k, n), super.both(any(k, k), 0) == 't1/0' ? n : 0)
        print(inside())

    pub fn e(self, k: X, flag: bool) -> X & {Ask}:
        let v = flag and perform Ask.ask(1) > 0 ? super.add(k) : super.add(k)
        let pair = (super.add(k), perform Ask.ask(2))
        let (a, b) = pair
        print(b)
        return v

    pub async fn wait(self, k: X) -> X:
        async fn later() -> X:
            return super.add(k)
        return await later()

async fn main() -> None:
    let text = `t{1}`
    B[string]().go(text)
    B[string]().h(text)
    let r = handle B[string]().e(text, true):
        effect Ask.ask(n) => resume n
    print(r)
    print(await B[string]().wait(text))
"""


def test_code_inside_a_method_calls_super(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        PROGRAM,
        "left\nright\nt1\nany('t1/1', 't1/1')\nt1/1\n"
        "left\nright\nt1\n1\nt1/2\n2\n"
        "left\nright\nleft\nright\n2\nt1\n"
        "left\nright\nt1\n",
    )
