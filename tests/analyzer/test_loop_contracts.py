"""The rules of `invariant` and `decreases`, for docs/examples/04-expert/30b-loop-contracts.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import analyze
from tests.analyzer.test_contracts import found

ALLOWED = {
    "a-body-can-hide-a-name": """\
fn f(n: int32) -> None:
    let i = 0
    let x = 1
    loop i < n:
        invariant x == 1
        let x = 'a'
        for i in 0..2:
            invariant i < 3
            print(`{i}{x}`)
        i += 1
""",
    "a-member-a-parameter-and-a-pattern-are-other-names": """\
pure fn takes(test: Callable[int32, bool]) -> bool:
    return true
record P:
    x: int32
fn f(ps: list[int32], p: P, o: Option[int32]) -> None:
    for x in ps:
        invariant p.x == 1 and takes(lambda x: int32 -> bool => x > 0)
        invariant match o:
            x: int32 => x > 1
            None => true
        print(x)
""",
    "every-measure-type-and-refinements": """\
type Small = int32 where value >= 0
fn f(a: byte, b: int8, c: int64, d: Small) -> None:
    loop:
        decreases a
        decreases b
        decreases c
        decreases d
        break
""",
    "inside-every-block": """\
class Counter:
    pub count: int32 = 0
    pub fn run(self) -> None:
        let i = 0
        if self.count == 0:
            loop i < 3:
                invariant i >= 0
                decreases 3 - i
                try:
                    loop i < 2:
                        decreases 2 - i
                        i += 1
                finally:
                    i += 1
""",
    "a-loop-without-a-break-returns": """\
fn f() -> int32:
    let i = 3
    loop:
        decreases i
        i -= 1
        if i == 1:
            return i
        else:
            return 0
""",
}


@pytest.mark.parametrize("source", ALLOWED.values(), ids=ALLOWED)
def test_accepted_loop_contracts(tmp_path: Path, source: str) -> None:
    analyze(tmp_path, source)


NAMED = (
    "The `invariant` of this loop cannot name its variable, which has no value before the first iteration and after "
    "the last one"
)


@pytest.mark.parametrize(
    ("header", "clause", "error"),
    [
        ("loop i < n", "invariant i", ("E0300", "assert requires bool condition, got int32")),
        ("loop i < n", "decreases 1.5", ("E0300", "`decreases` needs an integer, got float32")),
        ("loop i < n", "decreases (i, n)", ("E0300", "`decreases` needs an integer, got tuple[int32, int32]")),
        ("loop i < n", "invariant later > 0", ("E0361", "Undefined variable 'later'")),
        ("for x in values", "invariant x > 0", ("E0400", NAMED)),
        ("for k, x in values", "invariant k > 0", ("E0400", NAMED)),
        ("for x in values", "invariant `{x}`.len() < 3", ("E0400", NAMED)),
        (
            "loop i < n",
            "invariant noisy(i)",
            ("E0390", "The `invariant` clause of 'loop' must be pure but calls 'noisy', which prints"),
        ),
        (
            "loop i < n",
            "invariant values.append(1) == None",
            ("E0391", "The `invariant` clause of 'loop' must be pure but changes a value of the function around it"),
        ),
        (
            "loop i < n",
            "decreases limit",
            (
                "E0392",
                "The `decreases` clause of 'loop' must be pure but reads the module variable 'limit', which can change",
            ),
        ),
    ],
)
def test_rejected_loop_contracts(tmp_path: Path, header: str, clause: str, error: tuple[str, str]) -> None:
    source = f"""\
let limit = 3
fn noisy(x: int32) -> bool:
    print(x)
    limit := x
    return true
fn f(n: int32, values: list[int32]) -> None:
    let i = 0
    {header}:
        {clause}
        let later = 1
        i += later
"""
    [(code, line, message)] = found(tmp_path, source)
    assert (code, message) == error
    assert line == 9


def test_the_first_name_of_a_chain_is_a_variable(tmp_path: Path) -> None:
    source = """\
record P:
    x: int32
fn f(ps: list[P]) -> None:
    let x = P { x: 1 }
    for x in ps:
        invariant x.x == 1
        print(1)
"""
    assert found(tmp_path, source) == [("E0400", 6, NAMED)]


def test_a_loop_clause_does_not_wait_or_leave(tmp_path: Path) -> None:
    source = """\
async fn one() -> int32:
    return 1
async fn f() -> None:
    let i = 0
    loop i < 3:
        invariant (await one()) == 1
        i += 1
"""
    assert found(tmp_path, source) == [("E0400", 6, "`await` cannot be in the `invariant` of a loop")]
