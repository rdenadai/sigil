"""Collection literals release the elements evaluated before an early exit.

A later element may leave the expression through `try` or through a cancelled `await`.
Coverage programs: docs/examples/03-advanced/17-result-and-try.sl and
docs/examples/04-expert/21a-async-tasks.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

MK = "fn mk(s: string) -> string:\n    return `{s}-mk`\n\n"

# Each literal puts an owned string before the element that may leave early.
LITERALS = {
    "list": ("list[string]", "[mk('a'), {}, mk('c')]"),
    "set": ("set[string]", "{{mk('a'), {}}}"),
    "map": ("map[string, string]", "{{mk('k'): mk('v'), 'k2': {}}}"),
    "array": ("array[string, 3]", "![mk('a'), {}, mk('c')]"),
    "tuple": ("tuple[string, string]", "(mk('a'), {})"),
    "variadic tuple": ("tuple[string, ...]", "(mk('a'), {}, mk('c'))"),
}


@pytest.mark.parametrize(("kind", "literal"), LITERALS.values(), ids=LITERALS.keys())
def test_try_inside_a_collection_literal_releases_earlier_elements(tmp_path: Path, kind: str, literal: str) -> None:
    source = MK + (
        "fn parse(t: string) -> Result[string, string]:\n"
        "    if t == 'bad':\n        return Err(`bad {t}`)\n    return Ok(t)\n\n"
        f"fn build(t: string) -> Result[{kind}, string]:\n"
        f"    let xs: {kind} = {literal.format('try parse(t)')}\n"
        "    return Ok(xs)\n\n"
        "fn main() -> None:\n"
        "    match build('bad'):\n        Err(e) => print(e)\n        _ => print('ok')\n"
        "    match build('fine'):\n        Err(e) => print(e)\n        _ => print('ok')\n"
    )
    run_with_asan(tmp_path, source, "bad bad\nok\n")


@pytest.mark.parametrize(("kind", "literal"), LITERALS.values(), ids=LITERALS.keys())
def test_a_cancelled_await_inside_a_collection_literal_releases_earlier_elements(
    tmp_path: Path, kind: str, literal: str
) -> None:
    source = MK + (
        "async fn tick() -> None:\n    return\n\n"
        "async fn val(n: int32) -> string:\n    await tick()\n    await tick()\n    return `v{n}`\n\n"
        f"async fn build() -> {kind}:\n    return {literal.format('await val(1)')}\n\n"
        "async fn main() -> None:\n"
        "    let cancelled = spawn(build())\n"
        "    await tick()\n"
        "    cancel(cancelled)\n"
        "    let _ = await build()\n"
        "    print('done')\n"
    )
    run_with_asan(tmp_path, source, "done\n")
