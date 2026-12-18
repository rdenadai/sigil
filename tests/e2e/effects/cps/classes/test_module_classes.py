"""Effectful code using a class imported from another module.

Coverage programs: docs/examples/04-expert/20-effects.sl and docs/examples/03-advanced/12-modules-and-imports.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

MODULE = """module counter
effect Tick:
    fn next() -> int32:
        ...

export Tick
export class Counter:
    pub total: int32 = 0

    pub fn step(self) -> int32 & {Tick}:
        self.total += perform Tick.next()
        return self.total

    pub fn label(self, prefix: string) -> string & {Tick}:
        let n: int32 = perform Tick.next()
        return `{prefix}{n}`

    pub fn plain(self) -> int32:
        return self.total + 1
"""


@pytest.mark.parametrize(
    ("imports", "constructor"),
    [
        ("import counter", "counter.Counter()"),
        ("import counter as k", "k.Counter()"),
    ],
)
def test_effectful_function_constructs_qualified_class(tmp_path: Path, imports: str, constructor: str) -> None:
    (tmp_path / "counter.sl").write_text(MODULE, encoding="utf-8")
    run_with_asan(
        tmp_path,
        f"""{imports}
from counter import Tick

fn run() -> int32 & {{Tick}}:
    let c = {constructor}
    print(c.total)
    let n: int32 = perform Tick.next()
    return n

fn main() -> None:
    let total: int32 = handle run():
        effect Tick.next() => resume 2
    print(total)
""",
        "0\n2\n",
    )
