"""Where a lemma can be called, and what the call may do, for docs/examples/04-expert/32c-lemmas.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.test_contracts import found

LEMMA = """\
lemma fn small(n: int32, m: int32 = 2) -> None:
    requires n >= 0
    ensures n >= 0
    return
fn noisy(n: int32) -> int32:
    print(n)
    return n
"""

ALLOWED = {
    "in-every-block": """\
fn f(n: int32) -> Result[None, string]:
    small(1)
    if n > 1:
        small(1)
    else if n > 0:
        small(1)
    else:
        small(1)
    for i in 0..3:
        small(i)
    loop false:
        small(1)
    try:
        small(1)
    catch e:
        small(1)
    finally:
        small(1)
    return Ok(None)
""",
    "in-a-method-a-generic-an-async-function-and-a-test": """\
class Box:
    pub n: int32 = 1
    pub fn f(self) -> None:
        small(self.n)
fn same[T](value: T) -> T:
    small(1)
    return value
async fn later() -> int32:
    small(1)
    return 1
test "one":
    small(1)
    assert true
""".replace('"', "'"),
    "with-named-and-spread-arguments": """\
fn f() -> None:
    small(n=1, m=2)
    small(...(1, 2))
""",
    "arguments-that-only-read": """\
fn f(items: list[int32]) -> None:
    small(int32(items.len()) + abs(items.get(0)))
""",
}

REJECTED = {
    "as-the-value-of-a-variable": ("fn f() -> None:\n    let x = small(1)\n", "E0436"),
    "in-an-arm": ("fn f(n: int32) -> None:\n    match n:\n        1 => small(1)\n        _ => print(n)\n", "E0436"),
    "in-a-clause": ("fn f(n: int32) -> None:\n    requires small(n)\n    print(n)\n", "E0436"),
    "in-a-pipe": ("fn f() -> None:\n    1 |> small\n", "E0436"),
    "outside-of-functions": ("small(1)\n", "E0436"),
    "as-a-value": ("fn f() -> None:\n    let g = small\n", "E0436"),
    "with-output": ("fn f() -> None:\n    small(noisy(1))\n", "E0390"),
    "with-an-assignment": ("fn f() -> None:\n    let i: int32 = 1\n    small(i := 3)\n", "E0392"),
    "with-a-change-of-a-list": ("fn f(items: list[int32]) -> None:\n    small(items.pop() ?? 1)\n", "E0391"),
    "with-an-argument-that-breaks-it": ("fn f() -> None:\n    small(-1)\n", "E0401"),
}


@pytest.mark.parametrize("source", ALLOWED.values(), ids=ALLOWED)
def test_a_lemma_is_called_in_a_statement(tmp_path: Path, source: str) -> None:
    assert found(tmp_path, LEMMA + source) == []


@pytest.mark.parametrize(("source", "code"), REJECTED.values(), ids=REJECTED)
def test_a_lemma_is_nothing_but_a_statement(tmp_path: Path, source: str, code: str) -> None:
    assert [item[0] for item in found(tmp_path, LEMMA + source)] == [code]


def test_a_lemma_of_another_module(tmp_path: Path) -> None:
    source = "from proofs import small\nimport proofs\nfn f() -> None:\n    small(1)\n    proofs.small(2)\n"
    assert found(tmp_path, source, proofs=f"export {LEMMA}") == []
    source += "    let x = proofs.small\n"
    assert [item[:2] for item in found(tmp_path, source, proofs=f"export {LEMMA}")] == [("E0436", 6)]


def test_a_lemma_only_proves(tmp_path: Path) -> None:
    source = "lemma fn loud(n: int32) -> None:\n    ensures n == n\n    print(n)\n"
    assert found(tmp_path, source) == [("E0390", 3, "The lemma 'loud' is only a proof, but it prints")]


def test_a_lemma_can_call_itself_and_another_one(tmp_path: Path) -> None:
    source = """\
lemma fn down(n: int32) -> None:
    requires n >= 0
    ensures n >= 0
    decreases n
    small(n)
    if n > 0:
        down(n - 1)
"""
    assert found(tmp_path, LEMMA + source) == []
