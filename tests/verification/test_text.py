"""Strings in proofs: a length, and whether two are equal.

Coverage program: docs/examples/04-expert/32b-verified-strings.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.verification import verify
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3

TYPES = """const WORD = 'a\\n'

type Name = string where 0 < value.len() <= 8
type Trimmed = string where value.len() > 1 and value.trim() == value

record User:
    name: Name
    note: string = 'none'

pure fn kept(s: string) -> Trimmed:
    requires s.len() > 9
    ensures result.len() > 9
    return Trimmed(s)

"""


def _found(tmp_path: Path, function: str) -> list[tuple[str, str, str | None]]:
    findings = verify(*analyze(tmp_path, TYPES + function)).findings
    return [
        (item.code, item.message, item.note)  # type: ignore[attr-defined]
        for item in findings
        if not item.message.startswith("'kept' is not verified")  # type: ignore[attr-defined]
    ]


@pytest.mark.parametrize(
    "function",
    [
        # Only the empty string has no characters.
        "pure fn f(s: string) -> bool:\n    ensures result == (s == '')\n    return s.len() == 0\n",
        "pure fn f(s: string) -> bool:\n    ensures result\n    return len(s) >= 0 and s.len() + 1 > 0 and s == s\n",
        "pure fn f(s: string, t: string) -> bool:\n    ensures not result or s.len() == t.len()\n    return s == t\n",
        # The text of a literal is what its escapes mean, and characters count, not bytes.
        "pure fn f() -> bool:\n    ensures result\n"
        "    return '\\u{61}' == 'a' and 'é€'.len() == 2 and WORD.len() == 2 and WORD == 'a\\u{a}' and `ab` == 'ab'\n",
        "pure fn f(on: bool) -> string:\n    ensures result != 'c' and result.len() == 1\n    return on ? 'a' : 'b'\n",
        # The conditions of types.
        "pure fn f(u: User) -> int64:\n    ensures 0 < result <= 8\n    return 8 // u.name.len()\n",
        "pure fn f(s: string) -> User:\n    requires 2 < s.len() < 5\n    ensures result.note.len() == 4\n"
        "    return User { name: Name(s) }\n",
        "pure fn f(xs: list[Name], i: int64) -> string:\n    requires 0 <= i < xs.len()\n    ensures result != ''\n"
        "    return xs.get(i)\n",
        # A part of a condition has no translation, and the function does not need it.
        "pure fn f(s: Trimmed) -> bool:\n    ensures result\n    return s == s\n",
        "pure fn f(s: string) -> bool:\n    requires s.len() > 12\n    ensures result\n"
        "    return kept(s) == kept(s) and kept(s).len() > 9\n",
        # A loop that changes a string knows only its type and its invariant.
        "pure fn f(xs: list[string]) -> string:\n    ensures result != ''\n    let s = 'a'\n    for x in xs:\n"
        "        invariant s.len() > 0\n        if x != '':\n            s := x\n    return s\n",
    ],
)
def test_proven(tmp_path: Path, function: str) -> None:
    assert _found(tmp_path, function) == []


@pytest.mark.parametrize(
    ("function", "note"),
    [
        ("pure fn f(s: string) -> bool:\n    ensures not result\n    return s == 'it\\'s\\n'\n", "s = 'it\\'s\\n'"),
        (
            "pure fn f(s: string) -> bool:\n    ensures not result\n    return s.len() == 1\n",
            "s = '...' with 1 character",
        ),
        (
            "pure fn f(s: string, t: string) -> bool:\n    ensures result\n"
            "    return s == t or s.len() != 3 or t.len() != 3\n",
            "s = '...' with 3 characters, t = '...' with 3 characters",
        ),
        # Nothing is known of the text of a template.
        ("pure fn f(x: int8) -> string:\n    requires x == 1\n    ensures result == '1'\n    return `{x}`\n", "x = 1"),
        ("pure fn f(x: int8) -> string:\n    requires x == 0\n    return `{1 // x}`\n", "x = 0"),
    ],
)
def test_not_proven(tmp_path: Path, function: str, note: str) -> None:
    ((code, _, shown),) = _found(tmp_path, function)
    assert (code, shown) == ("E0425", f"counterexample: {note}")


@pytest.mark.parametrize(
    ("function", "reason"),
    [
        ("pure fn f(s: string) -> bool:\n    return s < 'a'\n", "the operator `<` here"),
        ("pure fn f(s: string) -> bool:\n    return 'a' in s\n", "the operator `in` here"),
        ("pure fn f(s: string) -> string:\n    return s.trim()\n", "the call of 'trim'"),
        ("pure fn f(x: int32) -> string:\n    return string(x)\n", "a conversion from int32 to string"),
        ("pure fn f(s: string) -> Trimmed:\n    return Trimmed(s)\n", "the call of 'trim', in 'Trimmed'"),
        (
            "pure fn f(s: string) -> int32:\n    let n = 0\n    for c in s:\n        n += 1\n    return n\n",
            "a loop over something other than a list or a range like `0..n`",
        ),
    ],
)
def test_not_modelled(tmp_path: Path, function: str, reason: str) -> None:
    assert _found(tmp_path, function) == [("E0427", f"'f' is not verified: it uses {reason}", None)]


STRICT = "@verify(strict)\npure fn f(x: A) -> int64:\n    return 100 // x.len()\n"


@pytest.mark.parametrize(
    ("condition", "found"),
    [
        # What the other parts say is still a fact, in any order.
        ("len(value) > 0 and value.trim() == value", []),
        ("value.trim() == value and (value != 'a' and value != '')", []),
        # A part of these says nothing alone.
        ("len(value) > 0 or value.trim() == value", ["E0425"]),
        ("not (len(value) == 0 and value.trim() == value)", ["E0425"]),
        ("value.trim() == value ? len(value) > 0 : true", ["E0425"]),
    ],
)
def test_a_part_of_a_condition_without_a_translation(tmp_path: Path, condition: str, found: list[str]) -> None:
    report = verify(*analyze(tmp_path, f"type A = string where {condition}\n{STRICT}"))
    assert [item.code for item in report.findings] == found
    assert report.failed == bool(found)
