"""What the real solver proves and refutes of Sigil functions.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.verification import CHECK_RESOURCES, Report, Request, verify
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3

HALF = """pure fn half(x: int32) -> int32:
    requires x >= 0
    ensures 0 <= result <= x
    return x // 2

"""
SHAPE = """enum Shape:
    Point
    Rect { width: int32, height: int32 }
    Named { name: float64 }
    Held { inner: Shape }

"""
PORT = "type Port = int32 where 1 <= value <= 65535\n\n"


def _verify(tmp_path: Path, source: str) -> Report:
    return verify(*analyze(tmp_path, source))


def _found(report: Report) -> list[tuple[str, str, int, str | None]]:
    return [(item.code, item.message, item.line, item.note) for item in report.findings]


@pytest.mark.parametrize(
    "source",
    [
        HALF,
        HALF
        + "pure fn quarter(x: int32) -> int32:\n    requires x >= 0\n    ensures result <= x\n    return half(half(x))\n",
        # A branch is an assumption, also after a function returned from the other one.
        "pure fn divide(a: int32, b: int32) -> int32:\n    if b == 0 or b == -1:\n        return 0\n    return a // b\n",
        "pure fn size(x: int32) -> int32:\n    requires x > -100\n    ensures result >= 0\n    if x < 0:\n"
        "        return -x\n    return x\n",
        PORT + "pure fn port(n: int32) -> Port:\n    if n < 1 or n > 65535:\n        return 80\n    return Port(n)\n",
        PORT + "pure fn double(p: Port) -> int32:\n    ensures 2 <= result <= 131070\n    return p * 2\n",
        # The refinement of a result is known to its caller.
        PORT + "fn read() -> Port:\n    requires true\n    return 80\n\n"
        "fn user() -> int32:\n    ensures result >= 1\n    return read()\n",
        # A pure function gives the same result for the same arguments.
        "pure fn pick(x: int32) -> int32:\n    requires x > 0\n    return x\n\n"
        "pure fn same(x: int32) -> int32:\n    requires x > 0\n    ensures result == 0\n    return pick(x) ^ pick(x)\n",
        "pure fn square(x: int32) -> int64:\n    return int64(x) * int64(x)\n",
        "pure fn low(x: int64) -> byte:\n    requires 0 <= x < 256\n    ensures int64(result) == x\n    return byte(x)\n",
        "pure fn negate(x: int8) -> int8:\n    requires x != -128\n    ensures -result == x\n    return -x\n",
        # Values with cases.
        "pure fn half(x: int32) -> Option[int32]:\n    ensures result is None or (result ?? 0) * 2 == x\n"
        "    return x % 2 == 0 ? x // 2 : None\n\n"
        "pure fn user(x: int32) -> int32:\n    return match half(x):\n        None => 0\n        n: int32 => n * 2\n",
        "pure fn divide(a: int32, b: int32) -> Result[int32, bool]:\n    ensures match result:\n"
        "        Ok(_) => b > 0\n        Err(e) => e and b <= 0\n"
        "    if b <= 0:\n        return Err(true)\n    return Ok(a // b)\n",
        SHAPE + "pure fn width(s: Shape) -> int32:\n    ensures result == 0 or s != Shape.Point\n"
        "    return match s:\n        Rect { width } => width\n        Named or Held => 1\n        _ => 0\n",
        # An `Option` compares with a value of its type and with None.
        "pure fn f(x: Option[int32]) -> int32:\n    requires x == 3 or x == None\n"
        "    ensures x == 3 or result == 7\n    return x ?? 7\n",
        # After a test for None the name is the value, also for `??` and in a loop.
        "pure fn f(x: Option[int32]) -> int32:\n    requires x is None or x < 100\n    ensures x is None or result == x + 1\n"
        "    if x is None:\n        return 0\n    return (x ?? 7) + 1\n",
        # So it is in an arm whose guard says that it is not None.
        "pure fn f(x: Option[int32], n: int32) -> int32:\n    ensures n != 1 or x is None or result == x\n"
        "    return match n:\n        1 if x is not None => x\n        _ => 0\n",
        "pure fn f(x0: Option[int32]) -> int32:\n    let x = x0\n    loop x is not None and x > 0:\n        invariant true\n"
        "        decreases x is not None ? x : 0\n        x := x - 1\n    return 0\n",
        "pure fn f(x: int32) -> Option[int32]:\n    requires 3 == x\n    ensures 3 == result and result != None\n"
        "    return x == 3 ? x : None\n",
        "pure fn f(x: Option[int64], y: int32) -> int64:\n    requires x == y\n    ensures result == int64(y)\n"
        "    return x ?? 0\n",
        # `in` a range is true for the numbers that a loop visits, also when it counts down.
        "pure fn f(x: int64) -> int64:\n    requires x in 0..10\n    ensures 0 <= result < 10\n    return x\n",
        "pure fn f(x: int32) -> int32:\n    requires x in 10..=3\n    ensures 3 <= result <= 10\n    return x\n",
        "pure fn f(x: byte, y: int8) -> bool:\n    requires x in 0..5 and y in 0..5\n    ensures result\n"
        "    return int32(x) < 5 and y < 5\n",
        "type Digit = int32 where value in 0..10\npure fn f(x: Digit) -> int32:\n"
        "    ensures result not in 10..20\n    return x\n",
        "pure fn f(x: int64) -> int64:\n    requires x in [1, 4]\n    ensures result != 2\n    return x\n",
        # The refinement of a part is known only in its case.
        PORT + "pure fn low(p: Option[Port]) -> int32:\n    ensures result >= 0\n    return match p:\n"
        "        None => 0\n        n: Port => n - 1\n",
    ],
)
def test_proven(tmp_path: Path, source: str) -> None:
    report = _verify(tmp_path, source)
    assert _found(report) == []
    assert report.proven > 0


@pytest.mark.parametrize(
    ("example", "count"),
    [("32-static-verification", 7), ("32a-verified-lists", 5), ("32b-verified-strings", 4), ("32c-lemmas", 8)],
)
def test_the_examples_are_proven(tmp_path: Path, example: str, count: int) -> None:
    source = (Path(__file__).parents[2] / f"docs/examples/04-expert/{example}.sl").read_text()
    report = _verify(tmp_path, source)
    assert _found(report) == []
    assert report.summary == f"verified {count} function(s), 0 not proven, 0 not verified"


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (
            "pure fn next(x: int32) -> int32:\n    ensures result > x\n    return x + 1\n",
            ("E0425", "cannot prove that this sum fits int32", 3, "counterexample: x = 2147483647"),
        ),
        (
            "pure fn negate(x: int8) -> int8:\n    return -x\n",
            ("E0425", "cannot prove that this negated value fits int8", 2, "counterexample: x = -128"),
        ),
        (
            "pure fn quotient(x: int8) -> int8:\n    return x // -1\n",
            ("E0425", "cannot prove that this quotient fits int8", 2, "counterexample: x = -128"),
        ),
        (
            "pure fn rest(x: byte) -> int32:\n    return 10 % int32(x)\n",
            ("E0425", "cannot prove that this divisor is not 0", 2, "counterexample: x = 0"),
        ),
        (
            "pure fn low(x: int32) -> byte:\n    requires 0 <= x <= 256\n    return byte(x)\n",
            ("E0425", "cannot prove that this value fits byte", 3, "counterexample: x = 256"),
        ),
        (
            "pure fn shifted(x: int32) -> int32:\n    requires 0 <= x <= 32\n    return 1 << x\n",
            ("E0425", "cannot prove that this shift count is from 0 to 31", 3, "counterexample: x = 32"),
        ),
        (
            "pure fn same(flag: bool) -> bool:\n    ensures result\n    return flag\n",
            ("E0425", "cannot prove that `ensures result` holds", 2, "counterexample: flag = false"),
        ),
        (
            "pure fn checked(x: int8) -> int8:\n    requires x < 1, 'too large'\n    assert x != 0\n    return x\n",
            ("E0425", "cannot prove that `assert x != 0` holds", 3, "counterexample: x = 0"),
        ),
        (
            PORT + "pure fn after(p: Port) -> Port:\n    return Port(p + 1)\n",
            (
                "E0425",
                "cannot prove that `Port requires 1 <= value <= 65535` holds",
                4,
                "counterexample: p = 65535",
            ),
        ),
        # Code of a function without a contract is followed, and named, from the call.
        (
            "fn inner(x: int8) -> int8:\n    return abs(x)\n\npure fn outer(x: int8) -> int8:\n    return inner(x)\n",
            (
                "E0425",
                "cannot prove that the absolute value fits int8",
                5,
                "counterexample: x = -128; in 'inner', at program.sl:2",
            ),
        ),
        (
            HALF + "fn caller(x: int32) -> int32:\n    if x > -2:\n        return half(x)\n    return 0\n",
            ("E0425", "cannot prove that `requires x >= 0` holds", 8, "counterexample: x = -1"),
        ),
    ],
)
def test_refuted(tmp_path: Path, source: str, found: tuple[str, str, int, str]) -> None:
    report = _verify(tmp_path, source)
    assert _found(report) == [found]
    assert report.unproven == 1


def test_a_counterexample_shows_the_calls_that_only_their_contract_describes(tmp_path: Path) -> None:
    report = _verify(tmp_path, HALF + "fn main() -> None:\n    assert half(8) == 4\n")
    (finding,) = report.findings
    assert finding.message == "cannot prove that `assert half(8) == 4` holds"
    assert finding.note.startswith("counterexample: half(8) = ")
    assert finding.help == "Only the contract of a called function is known here; a stronger `ensures` can help"


@pytest.mark.parametrize("clauses", ["requires false", "requires x > 3\n    requires x < 2"])
def test_a_contradiction_proves_nothing(tmp_path: Path, clauses: str) -> None:
    source = f"pure fn never(x: int32) -> int32:\n    {clauses}\n    ensures result == 1\n    return 0\n"
    report = _verify(tmp_path, source)
    assert _found(report) == [
        ("E0428", "the assumptions of 'never' can never hold together, so everything would follow from them", 2, None)
    ]
    assert (report.proven, report.unproven) == (0, 1)


def test_a_contract_that_no_result_can_keep_is_reported_where_it_is_used(tmp_path: Path) -> None:
    source = """pure fn odd(x: int32) -> int32:
    requires x > 0
    ensures result > x
    ensures result < x
    return x

pure fn user(x: int32) -> int32:
    requires x > 0
    ensures result == 7
    return odd(x)
"""
    codes = [(item.code, item.line) for item in _verify(tmp_path, source).findings]
    assert codes == [("E0425", 3), ("E0428", 10)]


def test_code_that_cannot_run_is_not_a_contradiction(tmp_path: Path) -> None:
    source = (
        HALF
        + """pure fn dead(x: int32) -> int32:
    requires x > 0
    if x < 0:
        return half(x)
    return half(x)
"""
    )
    assert _found(_verify(tmp_path, source)) == []


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (
            "pure fn half(x: float64) -> float64:\n    return x / 2.0\n",
            ("'half' is not verified: it uses a value of type float64", 1),
        ),
        (
            HALF + "class Box:\n    x: int32\n\n    fn get(self) -> int32:\n        return half(self.x)\n",
            ("'Box.get' is not verified: it is a method", 9),
        ),
        (HALF + "let first = half(4)\n", ("this code is not verified: only functions are", 6)),
        (  # Coverage: docs/examples/03-advanced/16j-arithmetic-protocols.sl
            "class M:\n    pub fn add(self, other: M) -> M:\n        return M()\n\n    pub fn equals(self, other: M) -> bool:\n"
            "        return false\n\nfn twice(a: M) -> M:\n    ensures result == a + a\n    return a + a\n",
            ("'twice' is not verified: it uses a value of type M", 8),
        ),
        (  # The method can stop the program.
            "class M:\n    n: int32 = 0\n\n    pub fn to_string(self) -> string:\n        return `{1 // self.n}`\n\n"
            "fn show(items: list[M]) -> int32:\n    ensures result == 1\n    print(items)\n    return 1\n",
            ("'show' is not verified: it uses text that a method of the program can write", 9),
        ),
        (
            "fn twice[T: Addable & Equatable](a: T) -> T:\n    ensures result == a + a\n    return a + a\n",
            ("'twice' is not verified: it is generic", 1),
        ),
        (  # Coverage: docs/examples/04-expert/20f-effect-places.sl
            "effect Ask:\n    fn ask() -> int32:\n        ...\n\nfn asks(i: int32) -> int32 & {Ask}:\n"
            "    ensures result > i\n    return perform Ask.ask()\n",
            ("'asks' is not verified: it has the effect Ask", 5),
        ),
    ],
)
def test_what_is_not_modelled_is_not_called_proven(tmp_path: Path, source: str, found: tuple[str, int]) -> None:
    report = _verify(tmp_path, source)
    assert [(item.code, item.message, item.line) for item in report.findings] == [("E0427", *found)]
    assert report.skipped == 1


def test_a_hard_fact_reaches_the_limit_of_the_solver(tmp_path: Path) -> None:
    source = """pure fn prime(a: int64, b: int64) -> bool:
    requires 2 < a < 3000000000
    requires 2 < b < 3000000000
    ensures not result
    return a * b == 2305843009213693951
"""
    report = verify(*analyze(tmp_path, source), Request(resources=CHECK_RESOURCES))
    # Whether the product fits int64 is decided or not by the version of the solver.
    assert {(item.code, item.note) for item in report.findings} == {("E0426", "it reached its resource limit")}


@pytest.mark.parametrize(
    ("source", "example"),
    [
        ("pure fn f(x: Option[int8]) -> int8:\n    return (x ?? 0) + 1\n", "x = 127"),
        (
            "pure fn f(x: int32) -> int32:\n    requires x in 10..3\n    ensures result in 3..10\n    return x\n",
            "x = 10",
        ),
        (
            "pure fn f(x: Option[int32]) -> int32:\n    requires x != 3\n    ensures result != 3\n    return x ?? 3\n",
            "x = None",
        ),
        (
            "pure fn f(x: Option[float64]) -> int32:\n    ensures result == 1\n    return x is None ? 0 : 1\n",
            "x = None",
        ),
        ("pure fn f(x: Option[float64]) -> int32:\n    ensures result == 1\n    return x is None ? 1 : 0\n", "x = ..."),
        (
            "pure fn f(x: Result[None, bool]) -> bool:\n    ensures result\n    return match x:\n"
            "        Ok(_) => true\n        Err(e) => e\n",
            "x = Err(false)",
        ),
        (
            SHAPE + "pure fn f(s: Shape) -> int32:\n    ensures result == 1\n    return match s:\n"
            "        Rect { width: 5, height: 6 } => 0\n        _ => 1\n",
            "s = Shape.Rect { width: 5, height: 6 }",
        ),
        (
            SHAPE + "pure fn f(s: Shape) -> int32:\n    ensures result == 1\n    return match s:\n"
            "        Held { inner: Point } => 0\n        _ => 1\n",
            "s = Shape.Held { inner: Shape.Point }",
        ),
        # Two values that nobody knows are not the same one.
        (
            "pure fn size(x: Option[float64]) -> int32:\n    requires x is not None\n    return 1\n\n"
            "pure fn f(x: Option[float64], y: Option[float64]) -> int32:\n    ensures result == 0\n"
            "    if x is None or y is None:\n        return 0\n    return size(x) ^ size(y)\n",
            "x = ..., y = ..., size(...) = ",
        ),
    ],
)
def test_the_counterexample_of_a_value_with_cases(tmp_path: Path, source: str, example: str) -> None:
    (found,) = _verify(tmp_path, source).findings
    assert found.code == "E0425"
    assert found.note.startswith(f"counterexample: {example}")


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("    return s == Shape.Point ? 0 : s == s ? 1 : 2\n", "a comparison of values that hold a float64"),
        ("    return match s:\n        Named { name } => int32(name)\n        _ => 0\n", "a value of type float64"),
        ("    return match s:\n        Named { name: 0.5 } => 1\n        _ => 0\n", "this pattern"),
        ("    let t = Shape.Named { name: 0.5 }\n    return 0\n", "a value of type float64"),
    ],
)
def test_what_a_hidden_field_does(tmp_path: Path, body: str, reason: str) -> None:
    (found,) = _verify(tmp_path, f"{SHAPE}pure fn f(s: Shape) -> int32:\n{body}").findings
    assert found.code == "E0427"
    assert reason in found.message


def test_code_without_a_translation_in_another_function_is_shown_at_the_call(tmp_path: Path) -> None:
    source = """pure fn half(n: int32) -> int32:
    return int32(float64(n) / 2.0)

pure fn port(n: int32) -> int32:
    return 1 + half(n)
"""
    _, found = _verify(tmp_path, source).findings
    assert (found.code, found.line, found.column) == ("E0427", 5, 16)
    assert found.message == "'port' is not verified: it uses the operator `/`, in 'half'"


def test_only_the_variants_that_a_type_can_have(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15h-gadts.sl
    source = """enum E[T]:
    N { value: int32 } -> E[int32]
    L { items: list[T], count: int32 } -> E[list[T]]
    B

pure fn low(e: E[int32]) -> int32:
    ensures result > 1
    return match e:
        N { value } => 2
        B => 1

pure fn high(e: E[string]) -> int32:
    ensures result == 3
    return match e:
        B => 3
"""
    (found,) = _verify(tmp_path, source).findings
    assert (found.code, found.note) == ("E0425", "counterexample: e = E[int32].B")
