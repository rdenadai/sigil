"""A junction converts as one value to an optional, wherever a value is stored."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_junction_result_is_stored_as_an_option(tmp_path: Path) -> None:
    # docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """class T:
    pub k: int32 = 4
    fn n(self) -> int32:
        return 1
    fn s(self) -> string:
        return `s {1}`
    fn put(self, o: Option[any[string]], b: int32) -> int32:
        if o is None:
            return 0
        return b
class H:
    pub o: Option[any[int32]]
    pub text: Option[any[string]]
    fn new(text: Option[any[string]]):
        self.text = text
fn give() -> Option[any[string]]:
    let y = any(T(), T())
    return y.s()
fn takes(o: Option[any[string]]) -> bool:
    return o is None
fn each(o: Option[string]) -> string:
    return o ?? 'none'
fn defaulted(n: int32, o: Option[any[string]] = None) -> string:
    if o is None:
        return `{n} none`
    return `{n} some`
fn inc(x: int32) -> int32:
    return x + 1
fn generic[X](o: Option[any[X]]) -> bool:
    return o is None
fn bools(o: Option[bool]) -> int32:
    return 7
fn wrap(ok: bool) -> Result[any[string], any[string]]:
    let y = any(T(), T())
    if ok:
        return Ok(y.s())
    return Err(y.s())
async fn later() -> Option[any[string]]:
    let y = any(T(), T())
    return y.s()
fn main() -> None:
    let y = any(T(), T())
    let x: Option[any[int32]] = y.n()
    print(x ?? any(9))
    let x2: Option[any[string]] = y.s()
    print(x2 ?? any('z'))
    x2 := y.s()
    print(x2 ?? any('z'))
    let x3: Option[any[int32]] = y.k
    print(x3 ?? any(9))
    let x4: Option[any[int32]] = y.n() + 1
    print(x4 ?? any(9))
    let x5: Option[any[int32]] = inc(y.n())
    print(x5 ?? any(9))
    print(give() ?? any('z'))
    print(takes(y.s()))
    print(takes(o=any('a', 'b')))
    print(takes(None))
    print(each(y.s()))
    print(defaulted(1, y.s()))
    print(defaulted(any(1, 2), y.s()))
    print(generic[string](y.s()))
    let h = H(y.s())
    print(h.text ?? any('z'))
    h.o := y.n()
    print(h.o ?? any(9))
    h.text := y.s()
    print(h.text ?? any('z'))
    print(T().put(y.s(), 3))
    print(y.put(y.s(), 3))
    let l: list[Option[any[string]]] = [y.s(), None]
    l.append(y.s())
    print(l.len())
    let m: map[string, Option[any[string]]] = {'a': y.s()}
    print(m.len())
    let neg: Option[any[int32]] = -y.n()
    print(neg ?? any(9))
    let wide: Option[any[int64]] = y.n()
    print(wide is None)
    let deep: Option[Option[any[string]]] = y.s()
    print(deep is None)
    let temporary: Option[any[string]] = any(T(), T()).s()
    print(temporary ?? any('z'))
    let f = takes
    print(f(y.s()))
    match wrap(true):
        Ok(v) => print(v)
        Err(v) => print('err')
    match wrap(false):
        Ok(v) => print('ok')
        Err(v) => print(v)
    let b = true
    let t: Option[any[string]] = b ? y.s() : any('n')
    print(t ?? any('z'))
""",
        "any(1, 1)\nany('s 1', 's 1')\nany('s 1', 's 1')\nany(4, 4)\nany(2, 2)\nany(2, 2)\n"
        "any('s 1', 's 1')\nfalse\nfalse\ntrue\nany('s 1', 's 1')\n1 some\n"
        "any('1 some', '2 some')\nfalse\nany('s 1', 's 1')\nany(1, 1)\nany('s 1', 's 1')\n3\n"
        "any(3, 3)\n3\n1\nany(-1, -1)\nfalse\nfalse\nany('s 1', 's 1')\nfalse\n"
        "any('s 1', 's 1')\nany('s 1', 's 1')\nany('s 1', 's 1')\n",
    )


def test_a_junction_result_is_stored_as_an_option_in_effectful_code(tmp_path: Path) -> None:
    # docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> string:
        ...
class T:
    fn s(self) -> string:
        return `s {1}`
fn takes(o: Option[any[string]]) -> bool:
    return o is None
fn work() -> string & {Ask}:
    let y = any(T(), T())
    let o: Option[any[string]] = y.s()
    let a = perform Ask.ask()
    o := y.s()
    let b = perform Ask.ask()
    return `{o is None} {takes(y.s())} {a}{b}`
fn opt() -> Option[any[string]] & {Ask}:
    let y = any(T(), T())
    let a = perform Ask.ask()
    return y.s()
fn main() -> None:
    let r = handle work():
        effect Ask.ask() => resume `r {1}`
    print(r)
    let q: Option[any[string]] = handle opt():
        effect Ask.ask() => resume `r {1}`
    print(q ?? any('z'))
""",
        "false false r 1r 1\nany('s 1', 's 1')\n",
    )
