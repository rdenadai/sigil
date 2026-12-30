"""A call through an associated type, which the class of the caller tells. See docs/examples/03-advanced/16-protocols.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

TYPES = """\
let seen: list[int64] = []
class L:
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'l'
class Src:
    pub fn first(self) -> L:
        return L()
class Num:
    pub fn first(self) -> int32:
        return 1
protocol Source:
    type Item
    fn first(self) -> Item
"""

BAD = {
    "assoc-chain": """\
pure fn f[S: Source](s: S) -> string:
    return `{s.first()}`
pure fn g[U: Source](u: U) -> string:
    return f(u)
fn u() -> string:
    return g(Src())
""",
    "assoc-two": """\
pure fn f[A: Source, B: Source](a: A, b: B) -> string:
    return `{b.first()}`
fn u() -> string:
    return f(Num(), Src())
""",
    "assoc-half": """\
pure fn f[A: Source, B: Source](a: A, b: B) -> string:
    return `{b.first()}`
pure fn g[U: Source](u: U) -> string:
    return f(Num(), u)
fn u() -> string:
    return g(Src())
""",
    "assoc-class": """\
class W[S: Source]:
    pub s: S
    fn new(s: S):
        self.s = s
    pub pure fn go(self) -> string:
        return `{self.s.first()}`
fn u() -> string:
    return W(Src()).go()
""",
    "assoc-list": """\
pure fn f[S: Source](s: S) -> string:
    let xs = [s.first()]
    return string(xs)
fn u() -> string:
    return f(Src())
""",
}

GOOD = {
    "assoc-chain": """\
pure fn f[S: Source](s: S) -> string:
    return `{s.first()}`
pure fn g[U: Source](u: U) -> string:
    return f(u)
fn u() -> string:
    return g(Num())
""",
}


@pytest.mark.parametrize("program", BAD.values(), ids=BAD)
def test_associated_with_an_effect_is_not_pure(tmp_path: Path, program: str) -> None:
    found = errors(tmp_path, TYPES + program)

    assert found
    assert {code for code, *_ in found} <= {"E0390", "E0391", "E0392", "E0393"}


@pytest.mark.parametrize("program", GOOD.values(), ids=GOOD)
def test_associated_without_an_effect_is_pure(tmp_path: Path, program: str) -> None:
    assert errors(tmp_path, TYPES + program) == []


@pytest.mark.parametrize(("case", "caller", "line"), [("assoc-two", "f", 18), ("assoc-half", "g", 20)])
def test_associated_text_uses_the_selected_receiver(tmp_path: Path, case: str, caller: str, line: int) -> None:
    source = TYPES + BAD[case]
    assert errors(tmp_path, source) == [("E0393", line, f"'{caller}' is declared pure but 'L.to_string' is not")]
    # The native backend also runs the positive case (test_native_associated_purity).
    # Python still cannot lower Item in either specialization, even without pure.
    assert errors(tmp_path, source.replace("b.first()", "a.first()")) == []
