"""A tuple literal that is taken apart gives the values themselves. See docs/examples/04-expert/29-pure-functions.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

BAD = {
    "swap": """\
pure fn f(p: list[int32]) -> int64:
    let x: list[int32] = []
    let y = p
    (x, y) := (y, x)
    x.append(1)
    return 1
""",
    "let-tuple": """\
pure fn f(p: list[int32]) -> int64:
    let (x, y) = (p, [1])
    x.append(1)
    return 1
""",
    "nested-tuple": """\
pure fn f(p: list[int32]) -> int64:
    let ((x, a), y) = ((p, [2]), [1])
    x.append(1)
    return 1
""",
    "match-tuple": """\
pure fn f(p: list[int32]) -> int64:
    match ([1], p):
        (a, b) => b.append(1)
    return 1
""",
    "swap-ternary": """\
pure fn f(p: list[int32], c: bool) -> int64:
    let (x, y) = c ? (p, [1]) : ([1], p)
    x.append(1)
    return 1
""",
    "for-tuple": """\
pure fn f(p: list[int32]) -> int64:
    for x in [p]:
        x.append(1)
    return 1
""",
}

GOOD = {
    "let-tuple": """\
pure fn f(p: list[int32]) -> int64:
    let (x, y) = (p, [1])
    y.append(1)
    return 1
""",
    "nested-tuple": """\
pure fn f(p: list[int32]) -> int64:
    let ((x, a), y) = ((p, [2]), [1])
    a.append(1)
    y.append(2)
    return 1
""",
    "match-tuple": """\
pure fn f(p: list[int32]) -> int64:
    match ([1], p):
        (a, b) => a.append(1)
    return 1
""",
}


@pytest.mark.parametrize("program", BAD.values(), ids=BAD)
def test_destructuring_with_an_effect_is_not_pure(tmp_path: Path, program: str) -> None:
    found = errors(tmp_path, program)

    assert found
    assert {code for code, *_ in found} <= {"E0390", "E0391", "E0392", "E0393"}


@pytest.mark.parametrize("program", GOOD.values(), ids=GOOD)
def test_destructuring_without_an_effect_is_pure(tmp_path: Path, program: str) -> None:
    assert errors(tmp_path, program) == []
