"""The rules of `requires`, `ensures` and `invariant`, for docs/examples/04-expert/30-contracts.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.schema import SemanticError
from tests.analyzer.purity.programs import analyze, errors


def found(folder: Path, source: str, **modules: str) -> list[tuple[str | None, int | None, str]]:
    try:
        return errors(folder, source, **modules)
    except SemanticError as error:
        return [(error.code, error.line, error.message)]


ALLOWED = {
    "result-is-a-name-elsewhere": """\
fn f(result: int32) -> int32:
    requires result > 0
    return result
fn g(x: int32) -> int32:
    ensures result > 0
    let result = x + 1
    return result
""",
    "pure-calls-and-fields": """\
class Cart:
    pub count: int32 = 0
    pub fn full(self) -> bool:
        return self.count > 10
fn add(cart: Cart, by: int32) -> None:
    requires not cart.full() and by > 0
    ensures cart.count >= by
    cart.count := cart.count + by
""",
    "many-clauses-of-a-method": """\
class Bag[T]:
    pub items: list[T] = []
    pub fn new(least: int32, most: int32):
        requires least > 0
        requires most > least
        print(most)
    pub fn put(self, item: T, times: int32) -> None:
        requires times > 0
        requires times < 9
        ensures self.items.len() > 0
        ensures times > 0
        self.items.append(item)
    pub static fn of(least: int32, most: int32) -> int32:
        requires least < 5
        requires most < 5
        return least
""",
    "generator-and-async-requires": """\
fn count(n: int32) -> iterator[int32]:
    requires n > 0
    yield n
async fn later(n: int32) -> int32:
    requires n > 0
    return n
""",
    "override-adds-ensures": """\
class A:
    pub fn f(self, x: int32) -> int32:
        requires x > 0
        return x
class B(A):
    pub override fn f(self, x: int32) -> int32:
        ensures result == x
        return x
""",
    "unknown-values-wait-for-the-run": """\
fn f(x: int32, y: int32) -> int32:
    requires x > y
    return x
fn g(x: int32) -> int32:
    return f(x, 3) + f(5 - 9, 3)
""",
    "a-pure-function-with-a-contract": """\
pure fn half(x: int32) -> int32:
    requires x % 2 == 0
    ensures result * 2 == x
    return x // 2
pure fn quarter(x: int32) -> int32:
    requires half(x) % 2 == 0
    return half(half(x))
""",
}


@pytest.mark.parametrize("source", ALLOWED.values(), ids=ALLOWED)
def test_accepted_contracts(tmp_path: Path, source: str) -> None:
    analyze(tmp_path, source)


REJECTED = {
    "main": (
        "fn main() -> None:\n    requires 1 < 2\n    print(1)\n",
        ("E0400", 2, "`main` has no caller, so it takes no contract"),
    ),
    "async-ensures": (
        "async fn f(x: int32) -> int32:\n    ensures result > 0\n    return x\n",
        ("E0400", 2, "'f' makes its result later, so it takes no `ensures`"),
    ),
    "generator-ensures": (
        "fn f(x: int32) -> iterator[int32]:\n    ensures x > 0\n    yield x\n",
        ("E0400", 2, "'f' makes its result later, so it takes no `ensures`"),
    ),
    "parameter-named-result": (
        "fn f(result: int32) -> int32:\n    ensures result > 0\n    return result\n",
        ("E0400", 2, "`result` is the value that 'f' returns, so no parameter can have that name"),
    ),
    "result-of-none": (
        "fn f(x: int32) -> None:\n    ensures result > 0\n    print(x)\n",
        ("E0361", 2, "Undefined variable 'result'"),
    ),
    "result-in-requires": (
        "fn f(x: int32) -> int32:\n    requires result > 0\n    return x\n",
        ("E0361", 2, "Undefined variable 'result'"),
    ),
    "not-a-bool": (
        "fn f(x: int32) -> int32:\n    requires x + 1\n    return x\n",
        ("E0300", 2, "`requires` takes a bool, not int32"),
    ),
    "invariant-not-a-bool": (
        "record R:\n    a: int32\n    invariant a\n",
        ("E0300", 3, "`invariant` takes a bool, not int32"),
    ),
    "constructor-ensures": (
        "class A:\n    pub n: int32\n    fn new(n: int32) -> None:\n        ensures n > 0\n        self.n = n\n",
        ("E0400", 4, "A constructor takes only `requires`: a class has no invariant"),
    ),
    "override-adds-requires": (
        """\
class A:
    pub fn f(self, x: int32) -> int32:
        return x
class B(A):
    pub override fn f(self, x: int32) -> int32:
        requires x > 1
        return x
""",
        ("E0400", 6, "An override cannot add a `requires`: code that calls 'f' through a base does not know it"),
    ),
    "bases-require-different-things": (
        """\
class A:
    pub fn f(self, x: int32) -> int32:
        requires x > 0
        return x
class B:
    pub fn f(self, x: int32) -> int32:
        return x
class C(A, B):
    pub n: int32 = 0
""",
        ("E0400", 8, "The bases 'A' and 'B' of 'C' require different things for 'f'"),
    ),
    "taken-method-without-the-promise": (
        """\
class A:
    pub fn f(self, x: int32) -> int32:
        return x
class B:
    pub fn f(self, x: int32) -> int32:
        ensures result == x
        return x
class C(A, B):
    pub n: int32 = 0
""",
        ("E0400", 8, "'C' takes 'f' from 'A', which does not keep the contract of 'B.f'"),
    ),
    "repr-c-record": (
        "@repr(C)\nrecord R:\n    a: int32\n    invariant a > 0\n",
        ("E0400", 4, "C code can build a value of a @repr(C) record, so it has no invariant"),
    ),
    "impure-call": (
        "fn show(x: int32) -> bool:\n    print(x)\n    return true\n"
        "fn f(x: int32) -> int32:\n    requires show(x)\n    return x\n",
        ("E0390", 5, "The `requires` clause of 'f' must be pure but calls 'show', which prints"),
    ),
    "clause-changes-the-object": (
        """\
class A:
    n: int32 = 0
    pub fn next(self) -> int32:
        self.n := self.n + 1
        return self.n
    pub fn f(self) -> int32:
        ensures self.next() > 0
        return 1
""",
        ("E0391", 7, "The `ensures` clause of 'A.f' must be pure but changes `self`"),
    ),
    "impure-body-of-a-pure-function": (
        "pure fn f(x: int32) -> int32:\n    requires x > 0\n    print(x)\n    return x\n",
        ("E0390", 3, "'f' is declared pure but prints"),
    ),
}


@pytest.mark.parametrize(("source", "error"), REJECTED.values(), ids=REJECTED)
def test_rejected_contracts(tmp_path: Path, source: str, error: tuple[str, int, str]) -> None:
    assert found(tmp_path, source) == [error]


SPAN = "record Span:\n    low: int32\n    high: int32\n    invariant low <= high\n"
LITERAL_CALLS = {
    "function": (
        "fn f(x: int32, y: int32 = 5) -> int32:\n    requires 0 < x <= y\n    return x\nlet a = f(6)\n",
        (4, "This call breaks the contract of 'f': requires 0 < x <= y"),
    ),
    "named-argument": (
        "fn f(x: int32, name: string) -> int32:\n    requires x == 1 or name != ''\n    return x\n"
        "let a = f(name='', x=2)\n",
        (4, "This call breaks the contract of 'f': requires x == 1 or name != ''"),
    ),
    "method": (
        """\
class A:
    pub fn f(self, x: int32) -> int32:
        requires x % 2 == 0
        return x
class B(A):
    pub override fn f(self, x: int32) -> int32:
        return x
let a = B().f(3)
""",
        (8, "This call breaks the contract of 'f': requires x % 2 == 0"),
    ),
    "constructor": (
        """\
class A:
    n: int32
    fn new(n: int32) -> None:
        requires n > 0
        self.n = n
class B(A):
    fn new() -> None:
        super(-1)
""",
        (8, "This call breaks the contract of 'new': requires n > 0"),
    ),
    "record": (
        f"{SPAN}let a = Span {{ low: 3, high: 1 }}\n",
        (5, "This value breaks the contract of 'Span': invariant low <= high"),
    ),
}


@pytest.mark.parametrize(("source", "error"), LITERAL_CALLS.values(), ids=LITERAL_CALLS)
def test_a_literal_that_breaks_a_contract_is_an_error(tmp_path: Path, source: str, error: tuple[int, str]) -> None:
    assert found(tmp_path, source) == [("E0401", *error)]


def test_an_imported_contract_is_known_to_the_caller_and_the_override(tmp_path: Path) -> None:
    shapes = f"""\
export {SPAN}
export class Shape:
    pub fn grow(self, by: int32) -> int32:
        requires by > 0
        return by
"""
    imports = "from shapes import Span, Shape\n"
    assert found(tmp_path, f"{imports}let a = Span {{ low: 3, high: 1 }}\n", shapes=shapes) == [
        ("E0401", 2, "This value breaks the contract of 'Span': invariant low <= high")
    ]
    override = "class Sub(Shape):\n    pub override fn grow(self, by: int32) -> int32:\n"
    assert found(tmp_path, f"{imports}{override}        return by\nlet a = Sub().grow(0)\n", shapes=shapes) == [
        ("E0401", 5, "This call breaks the contract of 'grow': requires by > 0")
    ]
    [error] = found(tmp_path, f"{imports}{override}        requires by > 1\n        return by\n", shapes=shapes)
    assert error[:2] == ("E0400", 4)


NAMED = """\
import config
from config import TOP
const LIMIT = 10
const NAME = 'x'
type Small = int32 where 0 < value < LIMIT
type Large = int32 where value >= TOP
type Other = string where value != NAME
fn low(n: int32) -> int32:
    requires n < LIMIT
    return n
class Tank:
    pub fn fill(self, n: int32) -> int32:
        requires n < config.TOP
        return n
class Deep(Tank):
    pub override fn fill(self, n: int32) -> int32:
        return n
record Row:
    size: int32
    invariant size < LIMIT
fn hidden(LIMIT: int32) -> int32:
    requires LIMIT < 100
    fn inner(n: int32) -> int32:
        requires n < LIMIT
        return n
    return inner(50)
fn main() -> None:
    print(hidden(60))
"""


@pytest.mark.parametrize(
    ("valid", "broken", "message"),
    [
        ("let a: Small = 9", "let a: Small = 10", "10 is not a valid Small: requires 0 < value < LIMIT"),
        ("let a: Large = 40", "let a: Large = 39", "39 is not a valid Large: requires value >= TOP"),
        ("let a: Other = 'y'", "let a: Other = 'x'", "'x' is not a valid Other: requires value != NAME"),
        ("low(9)", "low(10)", "This call breaks the contract of 'low': requires n < LIMIT"),
        ("Tank().fill(39)", "Tank().fill(40)", "This call breaks the contract of 'fill': requires n < config.TOP"),
        ("Deep().fill(39)", "Deep().fill(40)", "This call breaks the contract of 'fill': requires n < config.TOP"),
        (
            "print(Row { size: 9 })",
            "print(Row { size: 10 })",
            "This value breaks the contract of 'Row': invariant size < LIMIT",
        ),
    ],
)
def test_the_condition_reads_a_constant(tmp_path: Path, valid: str, broken: str, message: str) -> None:
    line = NAMED.count("\n") + 1
    assert errors(tmp_path, f"{NAMED}    {valid}\n", config="export const TOP = 40\n") == []
    assert errors(tmp_path, f"{NAMED}    {broken}\n", config="export const TOP = 40\n") == [("E0401", line, message)]


IMPORTED = """\
export const RATE: float64 = -1
export const SCALE = 2.5
export const OPEN = false
export const NAME = 'x'
export const COMPUTED = (1 + 1) * 2 - 1
export const LEFT = 17 % 10
"""


@pytest.mark.parametrize(
    ("condition", "valid", "broken"),
    [
        ("float64 where value > RATE", "0.5", "-1.0"),
        ("float64 where value > config.RATE", "0.5", "-1.0"),
        ("float32 where value < SCALE", "2.0", "2.5"),
        ("string where value != NAME", "'y'", "'x'"),
        ("string where value != config.NAME", "'y'", "'x'"),
        ("bool where value != OPEN", "true", "false"),
        ("int32 where value > config.COMPUTED", "4", "3"),
        ("int32 where value > config.LEFT", "8", "7"),
    ],
)
def test_the_condition_reads_an_imported_constant(tmp_path: Path, condition: str, valid: str, broken: str) -> None:
    # `again` exports the names a second time.
    start = f"import config\nfrom again import RATE, SCALE, OPEN, NAME\ntype Tested = {condition}\nlet a: Tested = "
    modules = {
        "config": IMPORTED,
        "again": "from config import RATE, SCALE, OPEN, NAME\nexport RATE, SCALE, OPEN, NAME\n",
    }
    assert errors(tmp_path, f"{start}{valid}\n", **modules) == []
    [(code, line, message)] = errors(tmp_path, f"{start}{broken}\n", **modules)
    assert (code, line) == ("E0401", 4)
    assert message.startswith(f"{broken} is not a valid Tested")


@pytest.mark.parametrize(
    ("clause", "good", "bad"),
    [
        ("part in ['day', 'month']", "'day', 1", "'days', 1"),
        ("part in {'day', KIND}", "'week', 1", "'days', 1"),
        ("part not in ['day']", "'days', 1", "'day', 1"),
        ("part.len() < 4", "'day', 1", "'days', 1"),
        ("n in (0..LIMIT)", "'day', 2", "'day', 3"),
        ("n in [1, LIMIT]", "'day', 3", "'day', 2"),
        ("part in ['day'] or n > 1", "'days', 2", "'days', 1"),
    ],
)
def test_membership_in_a_contract(tmp_path: Path, clause: str, good: str, bad: str) -> None:
    source = f"""\
const LIMIT = 3
const KIND = 'week'
record Step:
    part: string
    n: int32
    invariant {clause}
class Clock:
    pub fn new(part: string, n: int32):
        requires {clause}
        print(part)
    pub fn turn(self, part: string, n: int32) -> None:
        requires {clause}
        print(part)
    pub static fn of(part: string, n: int32) -> None:
        requires {clause}
        print(part)
fn wait(part: string, n: int32) -> None:
    requires {clause}
    print(part)
fn main() -> None:
"""

    def body(given: str) -> str:
        part, n = given.split(", ")
        return (
            f"    wait({given})\n    wait(n={n}, part={part})\n    let clock = Clock({good})\n    let other = Clock({given})\n"
            f"    clock.turn({given})\n    Clock.of({given})\n    print(Step {{ part: {part}, n: {n} }})\n"
        )

    assert errors(tmp_path, source + body(good)) == []
    first = source.count("\n") + 1
    call = "This call breaks the contract of '%s': requires " + clause
    assert errors(tmp_path, source + body(bad)) == [
        ("E0401", first, call.replace("%s", "wait")),
        ("E0401", first + 1, call.replace("%s", "wait")),
        ("E0401", first + 3, call.replace("%s", "new")),
        ("E0401", first + 4, call.replace("%s", "turn")),
        ("E0401", first + 5, call.replace("%s", "of")),
        ("E0401", first + 6, f"This value breaks the contract of 'Step': invariant {clause}"),
    ]


def test_a_method_with_the_name_len_is_not_the_length_of_a_string(tmp_path: Path) -> None:
    source = """\
class Bag:
    pub fn len(self) -> int64:
        return 5
fn f(bag: Bag, text: string) -> None:
    requires bag.len() == 5
    requires text.len() == 5
    print(text)
fn main() -> None:
    f(Bag(), 'seven..')
"""
    assert errors(tmp_path, source) == [("E0401", 9, "This call breaks the contract of 'f': requires text.len() == 5")]
