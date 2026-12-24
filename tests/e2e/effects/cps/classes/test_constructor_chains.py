"""Constructors with effects above the first parent, whose statements join the body of the derived one."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a constructor may perform.

PRELUDE = """effect Log:
    fn put(k: string) -> None:
        ...
    fn ask(k: int32) -> int32:
        ...
fn mk(k: int32) -> int32 & {Log}:
    return perform Log.ask(k)
"""

PROGRAMS = {
    "five_classes": (
        """class C0:
    pub n: int32 = 0
    fn new(a: int32) & {Log}:
        print(mk(a))
class C1(C0):
    fn new(a: int32) & {Log}:
        super(a + 1)
        mk(a)
        self.n := self.n + (perform Log.ask(a))
class C2(C1):
    fn new(a: int32) & {Log}:
        super(a + 1)
        mk(a)
        self.n := self.n + (perform Log.ask(a))
class C3(C2):
    fn new(a: int32) & {Log}:
        super(a + 1)
        mk(a)
        self.n := self.n + (perform Log.ask(a))
class C4(C3):
    fn new(a: int32) & {Log}:
        super(a + 1)
        mk(a)
        self.n := self.n + (perform Log.ask(a))
fn main() -> None:
    let e: C4 = handle C4(1):
        effect Log.put(k) => resume None
        effect Log.ask(k):
            print(k)
            return resume k
    print(e.n)
""",
        "5\n5\n4\n4\n3\n3\n2\n2\n1\n1\n10\n",
    ),
    "statements_that_call_methods": (
        """class C0:
    pub l: list[string] = ['p']
    pub o: Option[C0] = None
    fn new(a: int32) & {Log}:
        self.l.append(`q{perform Log.ask(a)}`)
        self.o?.say(perform Log.ask(a))
        self.say(mk(a - 1))
    pub fn say(self, a: int32) -> None:
        print(a)
class C1(C0):
    fn new(a: int32) & {Log}:
        super(a + 1)
        mk(a)
class C2(C1):
    fn new(a: int32) & {Log}:
        super(a + 1)
        print(self.l)
        perform Log.put(`q{a}`)
fn main() -> None:
    let e: C2 = handle C2(1):
        effect Log.put(k):
            print(k)
            return resume None
        effect Log.ask(k):
            print(k)
            return resume k
""",
        "3\n2\n2\n2\n[p, q3]\nq1\n",
    ),
}


@pytest.mark.parametrize("name", list(PROGRAMS))
def test_calls_that_perform_in_inherited_constructors(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, PRELUDE + source, expected)
