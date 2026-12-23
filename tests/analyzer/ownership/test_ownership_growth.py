"""The check reads each part of a function once, whatever is around it. docs/examples/04-expert/23-linear-types.sl."""

import sys
from collections.abc import Callable
from types import FrameType

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.ownership import OwnershipAnalyzerMixin
from tests.analyzer.ownership.programs import DECLARATIONS, parsed

DECLARATION = "    linear let t = Tx()\n"


def nested(count: int, opening: str, body: str, closing: str = "") -> str:
    """Put a statement inside `count` levels of another one."""
    lines = [f"{'    ' * (level + 1)}{opening}\n" for level in range(count)]
    lines.append(f"{'    ' * (count + 1)}{body}\n")
    if closing:
        for level in reversed(range(count)):
            lines.extend(f"{'    ' * (level + 1)}{line}\n" for line in closing.splitlines())
    return "".join(lines)


SHAPES: dict[str, Callable[[int], str]] = {
    "functions": lambda n: "".join(
        f"fn f{i}(c: bool) -> int32:\n{DECLARATION}    if c:\n        return t.commit()\n    return t.rollback()\n\n"
        for i in range(n)
    ),
    "variables": lambda n: "fn f(c: bool) -> None:\n"
    + "".join(f"    linear let t{i} = Tx()\n" for i in range(n))
    + "".join(f"    if c:\n        t{i}.commit()\n    else:\n        t{i}.rollback()\n" for i in range(n)),
    "branches": lambda n: f"fn f(c: bool) -> None:\n{DECLARATION}{'    if c:\n        t.n += 1\n' * n}    t.commit()\n",
    "returns through a finally": lambda n: "fn f(c: bool) -> Result[int32, string]:\n"
    + DECLARATION
    + f"    try:\n{'        if c:\n            return Ok(1)\n' * n}    finally:\n        t.commit()\n    return Ok(2)\n",
    "nested loops": lambda n: "fn f(c: bool) -> None:\n"
    + DECLARATION
    + nested(n // 4, "loop c:", "t.n += 1")
    + "    t.commit()\n",
    "nested finally": lambda n: "fn f(c: bool) -> Result[None, string]:\n"
    + DECLARATION
    + nested(n // 4, "try:", "t.n += 1", "finally:\n    print(1)")
    + "    t.commit()\n    return Ok(None)\n",
}


def calls_of_the_check(source: str, monkeypatch: pytest.MonkeyPatch) -> int:
    """Count the Python calls that the check makes, which does not depend on the machine."""
    count = 0
    check = OwnershipAnalyzerMixin._check_ownership

    def profile(frame: FrameType, event: str, argument: object) -> None:
        nonlocal count
        count += event == "call"

    def counted(self: SemanticAnalyzer) -> None:
        sys.setprofile(profile)
        try:
            check(self)
        finally:
            sys.setprofile(None)

    monkeypatch.setattr(OwnershipAnalyzerMixin, "_check_ownership", counted)
    SemanticAnalyzer(parsed(DECLARATIONS + source)).analyze()
    return count


@pytest.mark.parametrize("shape", SHAPES)
def test_the_cost_follows_the_size_of_the_program(shape: str, monkeypatch: pytest.MonkeyPatch) -> None:
    small, large = (calls_of_the_check(SHAPES[shape](n), monkeypatch) for n in (20, 80))
    assert small > 20
    assert large < small * 4.5


def test_a_program_without_these_variables_pays_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert calls_of_the_check("fn f() -> int32:\n    let t = Tx()\n    return t.commit()\n", monkeypatch) <= 2
