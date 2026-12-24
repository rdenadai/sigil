"""The result of a function that returns None, used where an Option is expected."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_none_result_becomes_an_empty_option(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/17-result-and-try.sl
    run_with_asan(
        tmp_path,
        """fn nothing() -> None:
    print('called')
fn number(x: Option[int32]) -> int32:
    return x ?? 3
fn text(x: Option[string]) -> string:
    return x ?? 'none'
fn empty() -> Option[string]:
    return nothing()
class Holder:
    pub v: Option[string]
    fn new(v: Option[string]):
        self.v = v
fn main() -> None:
    print(number(nothing()))
    print(text(nothing()))
    let (x, y) = (nothing(), 1)
    print(number(x))
    print(empty() ?? 'empty')
    let h = Holder(`full {1}`)
    h.v := nothing()
    print(h.v ?? 'field')
    let r: Result[None, string] = Ok(None)
    match r:
        Ok(v) => print(number(v))
        Err(e) => print(e)
""",
        "called\n3\ncalled\nnone\ncalled\n3\ncalled\nempty\ncalled\nfield\n3\n",
    )
