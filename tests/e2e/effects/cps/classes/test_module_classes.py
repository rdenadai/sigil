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


@pytest.mark.parametrize(
    ("imports", "constructor"),
    [
        ("import counter\nfrom counter import Tick", "counter.Counter()"),
        ("import counter as k\nfrom counter import Tick", "k.Counter()"),
        ("from counter import Counter, Tick", "Counter()"),
        ("from counter import Counter as Tally, Tick", "Tally()"),
    ],
)
def test_methods_of_imported_class_perform_effects(tmp_path: Path, imports: str, constructor: str) -> None:
    (tmp_path / "counter.sl").write_text(MODULE, encoding="utf-8")
    run_with_asan(
        tmp_path,
        f"""{imports}

fn run() -> int32 & {{Tick}}:
    let c = {constructor}
    let a: int32 = c.step()
    let b: int32 = c.step()
    print(c.label('n'))
    return a + b + c.plain()

fn main() -> None:
    let c = {constructor}
    let total: int32 = handle run():
        effect Tick.next() => resume 2
    print(total)
    let direct: int32 = handle c.step():
        effect Tick.next() => resume 10
    print(direct)
    let text: string = handle c.label('x'):
        effect Tick.next() => resume 7
    print(text)
    let staged: string = handle c.label(string(perform Tick.next())):
        effect Tick.next() => resume 3
    print(staged)
    let pure: int32 = handle c.plain():
        effect Tick.next() => resume 0
    print(pure)
    print(c.plain())
""",
        "n2\n11\n10\nx7\n33\n11\n11\n",
    )


def test_inherited_method_of_qualified_class_performs_effect(tmp_path: Path) -> None:
    (tmp_path / "counter.sl").write_text(
        MODULE
        + """
export class Stepper(Counter):
    pub fn twice(self) -> int32 & {Tick}:
        self.step()
        return self.step()
""",
        encoding="utf-8",
    )
    run_with_asan(
        tmp_path,
        """import counter
from counter import Tick

class Counter:
    pub fn step(self) -> int32:
        return 100

fn run() -> int32 & {Tick}:
    let s = counter.Stepper()
    let first: int32 = s.step()
    let second: int32 = s.twice()
    return first + second

fn main() -> None:
    let own = Counter()
    print(own.step())
    let s = counter.Stepper()
    let direct: int32 = handle s.step():
        effect Tick.next() => resume 4
    print(direct)
    let total: int32 = handle run():
        effect Tick.next() => resume 1
    print(total)
""",
        "100\n4\n4\n",
    )


def test_effectful_function_calls_qualified_static_method(tmp_path: Path) -> None:
    (tmp_path / "tags.sl").write_text(
        """module tags
effect Num:
    fn get() -> int32:
        ...

export Num
export class Tag:
    static pub fn make(tag: string) -> string & {Num}:
        return `{tag}{perform Num.get()}`
""",
        encoding="utf-8",
    )
    run_with_asan(
        tmp_path,
        """import tags
from tags import Num

fn work() -> string & {Num}:
    print(tags.Tag.make('p'))
    let b = tags.Tag.make('y')
    return b

fn main() -> None:
    let k: int32 = 0
    let s: string = handle work():
        effect Num.get():
            k += 1
            return resume k
    print(s)
""",
        "p1\ny2\n",
    )
