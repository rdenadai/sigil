"""String templates that a later part leaves early.

Coverage programs: docs/examples/01-basics/05-strings-and-interpolation.sl and
docs/examples/04-expert/21-async-await.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_template_left_by_try_or_by_a_cancelled_await_releases_its_parts(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """import std.files.io as io
import std.chrono.time as time

fn same(text: string) -> string:
    return text

fn parsed(ok: bool) -> Result[string, string]:
    if ok:
        return Ok('parsed')
    return Err('failed')

fn describe(name: string, ok: bool) -> Result[string, string]:
    return Ok(`{name}{name}: {1 + 1} {same(name)} {same(try parsed(ok))}`)

fn show(result: Result[string, string]) -> None:
    let text = match result:
        Err(e) => e
        Ok(description) => description
        _ => ''
    print(text)

async fn slow() -> string:
    await time.sleep(time.milliseconds(50))
    return 'never'

async fn work(name: string) -> None:
    print(`{name}{name}: {1 + 1} {same(name)} {same(await slow())}`)

async fn main() -> None:
    show(describe('a', true))
    show(describe('b', false))
    let task = spawn(work('c'))
    await time.sleep(time.milliseconds(1))
    cancel(task)
""",
        expected="aa: 2 a parsed\nfailed\n",
    )
