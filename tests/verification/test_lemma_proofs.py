"""What the call of a lemma says, and which lemmas say nothing.

Coverage program: docs/examples/04-expert/32c-lemmas.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.module_compiler import compile_module_graph
from src.verification import Report, Request, verify
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3

TOTAL = """\
pure fn total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures 0 <= result <= int64(n) * 1000
    decreases n
    return n == 0 ? 0 : int64(n) + total(n - 1)

lemma fn closed(n: int32) -> None:
    requires 0 <= n <= 1000
    ensures total(n) * 2 == int64(n) * (int64(n) + 1)
    decreases n
    if n > 0:
        closed(n - 1)

"""
USER = """\
pure fn user(n: int32) -> int32:
    ensures result > 0
    claim(n)
    return n
"""


def _verify(tmp_path: Path, source: str, request: Request = Request()) -> Report:
    return verify(*analyze(tmp_path, source), request)


def _found(report: Report) -> list[tuple[str, int]]:
    return [(item.code, item.line) for item in report.findings]


PROVEN = {
    "an-induction": """\
pure fn quick(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures result == total(n)
    closed(n)
    return int64(n) * (int64(n) + 1) // 2
""",
    "in-a-loop-and-in-main": """\
fn main() -> None:
    for i in 0..1000:
        invariant 0 <= i <= 1000
        closed(i)
        assert total(i) * 2 == int64(i) * int64(i + 1)
""",
    "in-the-branch-that-needs-it": """\
pure fn twice(n: int32) -> int64:
    ensures result == 0 or result == int64(n) * int64(n + 1)
    requires n < 2000
    if n < 0 or n > 1000:
        return 0
    closed(n)
    return total(n) * 2
""",
    "with-the-result-of-a-function": """\
pure fn half(n: int32) -> int32:
    requires n >= 0
    ensures 0 <= result <= n
    return n // 2
pure fn quick(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures result == total(half(n)) * 2
    let m = half(n)
    closed(half(n))
    return int64(m) * (int64(m) + 1)
""",
    "one-lemma-for-another": """\
lemma fn again(n: int32) -> None:
    requires 0 <= n <= 900
    ensures total(n + 1) * 2 == int64(n + 1) * (int64(n) + 2)
    closed(n + 1)
pure fn quick(n: int32) -> int64:
    requires 0 <= n <= 900
    ensures result == total(n + 1) * 2
    again(n)
    return int64(n + 1) * (int64(n) + 2)
""",
}


@pytest.mark.parametrize("source", PROVEN.values(), ids=PROVEN)
def test_a_proven_lemma_is_a_fact(tmp_path: Path, source: str) -> None:
    assert _found(_verify(tmp_path, TOTAL + source)) == []


def test_without_the_call_nothing_is_known(tmp_path: Path) -> None:
    source = PROVEN["an-induction"].replace("    closed(n)\n", "")
    assert _found(_verify(tmp_path, TOTAL + source)) == [("E0425", 16)]


# Each `claim` would prove the function after it. The lines are those of the findings about the lemmas.
WITHOUT_PROOF = {
    "false": ("lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    return\n", [("E0425", 2)]),
    "without-an-end": ("lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    claim(n)\n", [("E0425", 1)]),
    "with-a-measure-that-does-not-get-smaller": (
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    decreases 1\n    claim(n)\n",
        [("E0425", 4), ("E0425", 2)],
    ),
    "with-a-loop-without-an-end": (
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    loop n <= 0:\n        assert true\n",
        [("E0425", 1)],
    ),
    "through-another-lemma": (
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    other(n)\n"
        "lemma fn other(n: int32) -> None:\n    ensures n > 0\n    claim(n)\n",
        [("E0425", 2), ("E0425", 1), ("E0425", 5), ("E0425", 4)],
    ),
    "with-an-impossible-requires": (
        "lemma fn claim(n: int32) -> None:\n    requires n > 0 and n < 0\n    ensures n > 0\n    return\n",
        [("E0428", 2), ("E0425", 7)],
    ),
    "that-rests-on-a-false-one": (
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    other(n)\n"
        "lemma fn other(n: int32) -> None:\n    ensures n > 0\n    return\n",
        [("E0425", 2), ("E0425", 5)],
    ),
    "that-rests-on-a-function-without-a-proof": (
        "pure fn more(n: int32) -> int32:\n    ensures result == 1\n    return n\n"
        "lemma fn claim(n: int32) -> None:\n    ensures more(n) == 1 and (n > 0 or more(n) != n)\n    return\n",
        [("E0425", 2), ("E0425", 4)],
    ),
    "that-stops": (
        "lemma fn claim(n: int32) -> None:\n    ensures 1 // n == 1 // n and n > 0\n    assert n > 0\n",
        [("E0425", 3)],
    ),
}


@pytest.mark.parametrize(("lemma", "lines"), WITHOUT_PROOF.values(), ids=WITHOUT_PROOF)
def test_a_lemma_without_a_proof_is_no_fact(tmp_path: Path, lemma: str, lines: list[tuple[str, int]]) -> None:
    report = _verify(tmp_path, lemma + USER)
    assert _found(report) == [*lines, ("E0425", 2 + lemma.count("\n"))]
    assert "There is no complete proof of 'claim'" in report.findings[-1].help
    assert report.proven == 0


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        # The call does not run for the other numbers.
        (
            "lemma fn claim(n: int32) -> None:\n    requires n > 5\n    ensures n > 3\n    return\n"
            "pure fn f(n: int32) -> int32:\n    ensures result > 3\n    if n > 5:\n        claim(n)\n    return n\n",
            [6],
        ),
        # No check of its `requires` stops the program.
        (
            "lemma fn claim(n: int32) -> None:\n    requires n > 5\n    ensures n > 3\n    return\n"
            "pure fn f(n: int32) -> int32:\n    ensures result > 3\n    claim(n)\n    return n\n",
            [7, 6],
        ),
        # Nor one of its arguments.
        (
            "lemma fn claim(n: int32) -> None:\n    ensures n * 0 == 0\n    return\n"
            "pure fn f(n: int32) -> int32:\n    ensures result != 0\n    claim(9 // n)\n    return n\n",
            [6, 5],
        ),
        (
            "pure fn wrong(n: int32) -> int32:\n    ensures false\n    return n\n"
            "lemma fn claim(n: int32) -> None:\n    ensures n * 0 == 0\n    return\n"
            "pure fn f(n: int32) -> int32:\n    ensures result != 0\n    claim(wrong(n))\n    return n\n",
            [2, 8],
        ),
        # What a function that runs says after a lemma is not known before it.
        (
            "lemma fn claim(n: int32) -> None:\n    requires n > 5\n    ensures n > 3\n    return\n"
            "pure fn f(n: int32) -> int32:\n    claim(n)\n    assert n > 5\n    return 8 // n\n",
            [6, 7],
        ),
    ],
)
def test_the_call_checks_nothing(tmp_path: Path, source: str, lines: list[int]) -> None:
    assert _found(_verify(tmp_path, source)) == [("E0425", line) for line in lines]


GENERIC = "pure fn same[T](value: T) -> T:\n    return value\n"


@pytest.mark.parametrize(
    ("lemma", "call"),
    [
        ("lemma fn claim(s: string) -> None:\n    ensures s < 'a' or s >= 'a'\n    return\n", "claim('b')"),
        ("lemma fn claim(x: float64) -> None:\n    ensures x == x or x != x\n    return\n", "claim(1.5)"),
        (GENERIC + "lemma fn claim(n: int32) -> None:\n    ensures same(n) == n\n    return\n", "claim(n)"),
    ],
    ids=["an-order-of-strings", "a-float", "a-generic-function"],
)
def test_a_lemma_without_a_translation_leaves_its_caller_as_it_is(tmp_path: Path, lemma: str, call: str) -> None:
    source = f"{lemma}@verify(strict)\npure fn user(n: int32) -> int32:\n    requires n > 0\n    {call}\n    return 100 // n\n"
    report = _verify(tmp_path, source)
    assert [(item.code, item.severity) for item in report.findings if item.line <= lemma.count("\n")] == [
        ("E0427", "warning")
    ] * len(report.findings)
    assert not report.failed and (report.proven, report.skipped) == (1, len(report.findings))
    # The solver knows nothing from the call.
    source = source.replace("requires n > 0", "requires n >= 0")
    assert _found(_verify(tmp_path, source))[-1] == ("E0425", source.count("\n"))


def test_a_lemma_after_one_without_a_translation_is_still_a_fact(tmp_path: Path) -> None:
    """All lemmas count at first, so the second one believes in the first one until that fails."""
    source = """\
lemma fn claim(n: int32) -> None:
    requires n > 3
    ensures n > 0
    order('a')
lemma fn order(s: string) -> None:
    ensures s < 'a' or s >= 'a'
    return
pure fn user(n: int32) -> int32:
    requires n > 3
    ensures result > 0
    claim(n)
    return n
"""
    report = _verify(tmp_path, source)
    assert _found(report) == [("E0427", 6)] and report.proven == 2
    # Two that wait for each other both fail.
    source = """\
lemma fn claim(n: int32) -> None:
    requires n >= 0
    ensures 'a' < 'b' and n > 0
    decreases n
    if n > 0:
        other(n - 1)
lemma fn other(n: int32) -> None:
    requires n >= 0
    ensures 'a' < 'b' and n > 0
    decreases n
    if n > 0:
        claim(n - 1)
pure fn user(n: int32) -> int32:
    requires n >= 0
    ensures result > 0
    claim(n)
    return n
"""
    assert _found(_verify(tmp_path, source)) == [("E0427", 3), ("E0427", 9), ("E0425", 15)]


@pytest.mark.parametrize(
    "lemma",
    [
        "type Positive = int32 where good(value)\n"
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    let p = Positive(n)\n",
        "type Positive = int32 where good(value)\n"
        "lemma fn about(p: Positive) -> None:\n    ensures p > 0\n    return\n"
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    about(Positive(n))\n",
        "record Box:\n    n: int32\n    invariant good(n)\n"
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    let box = Box { n: n }\n",
        "record Box:\n    n: int32\n    invariant good(n)\n"
        "lemma fn about(box: Box) -> None:\n    ensures box.n > 0\n    return\n"
        "lemma fn claim(n: int32) -> None:\n    ensures n > 0\n    about(Box { n: n })\n",
    ],
    ids=["a-type", "a-type-in-a-call", "a-record", "a-record-in-a-call"],
)
def test_a_circle_through_a_condition_proves_nothing(tmp_path: Path, lemma: str) -> None:
    """`good` is right only because of `claim`, which rests on the type or the record, whose condition is `good`."""
    good = "pure fn good(n: int32) -> bool:\n    ensures result == (n > 0)\n    claim(n)\n    return true\n"
    report = _verify(tmp_path, lemma + good + USER)
    assert report.proven == 0
    last = lemma.count("\n")
    assert _found(report)[-2:] == [("E0425", last + 2), ("E0425", last + 6)]


def test_a_lemma_about_its_caller_proves_nothing(tmp_path: Path) -> None:
    source = USER + "lemma fn claim(n: int32) -> None:\n    ensures user(n) > 0\n    return\n"
    assert _found(_verify(tmp_path, source)) == [("E0425", 2), ("E0427", 6)]


def test_an_endless_lemma_leaves_its_caller_as_it_is(tmp_path: Path) -> None:
    source = """\
lemma fn claim(n: int32) -> None:
    ensures n > 0
    claim(n)
pure fn user(n: int32) -> int32:
    requires n > 0
    ensures result > 0
    claim(n)
    return n
"""
    report = _verify(tmp_path, source)
    assert _found(report) == [("E0425", 1)]
    assert (report.proven, report.partial) == (1, 0)


def test_a_strict_lemma_needs_a_proof(tmp_path: Path) -> None:
    source = "@verify(strict)\n" + WITHOUT_PROOF["without-an-end"][0]
    report = _verify(tmp_path, source, Request(only_strict=True))
    assert _found(report) == [("E0425", 2)] and report.failed


def test_strict_code_can_use_other_lemmas(tmp_path: Path) -> None:
    strict = "@verify(strict)\n" + PROVEN["an-induction"]
    report = _verify(tmp_path, TOTAL + strict, Request(only_strict=True))
    assert _found(report) == [] and not report.failed
    report = _verify(tmp_path, WITHOUT_PROOF["false"][0] + "@verify(strict)\n" + USER, Request(only_strict=True))
    assert [(item.code, item.severity) for item in report.findings] == [("E0425", "warning"), ("E0425", "error")]


def _code(tmp_path: Path, source: str) -> str:
    graph, analyses = analyze(tmp_path, source)
    verify(graph, analyses, Request(removes=True))
    return compile_module_graph(graph, analyses)


def test_a_check_goes_only_with_a_proven_lemma(tmp_path: Path) -> None:
    code = _code(tmp_path, TOTAL + PROVEN["an-induction"])
    assert "ensures result == total(n)" not in code
    for lemma, _ in WITHOUT_PROOF.values():
        assert "ensures result > 0" in _code(tmp_path, lemma + USER)


def test_an_unproven_lemma_changes_no_removal(tmp_path: Path) -> None:
    user = "pure fn user(n: int32) -> int32:\n    requires n > 0\n    ensures result > 0\n    claim(n)\n    return 9 // n + 1\n"
    lemma = WITHOUT_PROOF["false"][0]
    without = "\n" * lemma.count("\n") + user.replace("    claim(n)", "")
    assert _code(tmp_path, lemma + user) == _code(tmp_path, without)
