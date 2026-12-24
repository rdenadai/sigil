"""A program without its proven checks does the same when lists and objects change behind another name.

Coverage program: docs/examples/04-expert/32a-verified-lists.sl
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.verification.solver import needs_z3

pytestmark = [pytest.mark.e2e, needs_z3, E2E_SKIP]

LISTS = """fn cut(xs: list[int32]) -> None:
    requires xs.len() >= 0
    let _ = xs.remove(0)

fn touch(xs: list[int32]) -> None:
    requires xs.len() >= 0
    xs.append(1)

pure fn mk(n: int32) -> list[int32]:
    ensures result.len() == 1
    return [n]

pure fn size(xs: list[int32]) -> int64:
    ensures 0 <= result < 1000
    return xs.len()

pure fn sizes(m: list[list[int32]]) -> int64:
    ensures 0 <= result < 1000
    return m.get(0).len()

pure fn maybe(n: int32) -> Option[list[int32]]:
    ensures result is not None
    return [n]

"""
NESTED = "        let a0 = xs\n" + "".join(
    f"        let a{step + 1} = [{', '.join([f'...a{step}'] * 8)}]\n" for step in range(16)
)
BOX = """class Box:
    pub size: int32 = 1

fn grow(b: Option[Box], by: int32) -> None:
    requires by > 0
    match b:
        x: Box => x.size += by
        _ => print(0)

pure fn peek(b: Option[Box]) -> int32:
    ensures 0 <= result < 100
    return match b:
        x: Box => x.size
        _ => 0

"""


def _run(tmp_path: Path, source: str, *options: str) -> tuple[int, str, str, str]:
    path = tmp_path / "program.sl"
    path.write_text(source)
    done = compile_program(path, tmp_path / "build", "--run", *options)
    said = [line for line in done.stderr.splitlines() if re.match(r"Runtime error|contract violated|  -->", line)]
    return done.returncode, done.stdout, "\n".join(said), done.stderr


def _same(tmp_path: Path, source: str) -> tuple[int, str]:
    """What a program does, which has to be the same without its proven checks."""
    status, shown, stop, _ = _run(tmp_path, source)
    other_status, other_shown, _, said = _run(tmp_path, source, "--verify=remove")
    assert (other_status, other_shown, stop in said) == (status, shown, True), said
    assert "removed " in said
    return status, shown


@pytest.mark.parametrize(
    "source",
    [
        # Each call makes a list of its own.
        LISTS + "fn f(n: int32) -> int32:\n    requires n > 0\n    let a = mk(n)\n    cut(a)\n    let b = mk(n)\n"
        "    return a.get(0) + b.get(0)\n\nfn main() -> None:\n    print(f(4))\n",
        LISTS + "fn f(n: int32) -> int32:\n    requires n > 0\n    let a = maybe(n) ?? [n]\n    cut(a)\n"
        "    let b = maybe(n) ?? [n]\n    return a.get(0) + b.get(0)\n\nfn main() -> None:\n    print(f(4))\n",
        # The two branches make their own.
        LISTS + "fn f(n: int32) -> int32:\n    requires n > 0\n    let s = 0\n    if n > 3:\n"
        "        s := mk(3).get(0)\n    else:\n        let a = mk(3)\n        cut(a)\n        s := a.get(0)\n"
        "    return s\n\nfn main() -> None:\n    print(f(4))\n    print(f(1))\n",
        # A list in a list changes, and the list around it stays.
        LISTS + "fn f(xs: list[int32], n: int32) -> int32:\n    requires n > 0\n    let m = [xs]\n"
        "    let a = size(m.get(0))\n    touch(xs)\n    let b = size(m.get(0))\n    let ys = [n, n]\n"
        "    return ys.get(1 + b - a)\n\nfn main() -> None:\n    print(f([1], 5))\n",
        LISTS + "fn f(xs: list[int32], n: int32) -> int32:\n    requires n > 0\n    let m = [xs]\n"
        "    let a = sizes(m)\n    touch(xs)\n    let b = sizes(m)\n    let ys = [n, n]\n"
        "    return ys.get(1 + b - a)\n\nfn main() -> None:\n    print(f([1], 5))\n",
        # So does an object in an `Option`.
        BOX + "fn f(b: Option[Box]) -> int32:\n    requires b is not None\n    let x = peek(b)\n    grow(b, 2)\n"
        "    let y = peek(b)\n    return 10 // (2 + x - y)\n\nfn main() -> None:\n    print(f(Box()))\n",
        # No list is that long, but the branch does not run.
        f"fn f(xs: list[int32], on: bool) -> int32:\n    requires xs.len() > 0\n    if on:\n{NESTED}"
        "        print(a16.len())\n    return 1 // (xs.len() == 2 ? 0 : 1)\n\nfn main() -> None:\n"
        "    print(f([1], false))\n    print(f([1, 2], false))\n",
        "fn f(xs: list[int32], n: int64) -> int32:\n    requires xs.len() > 0\n    let ys = [...xs]\n    if n > 0:\n"
        "        for i in 0..n:\n            invariant ys.len() == xs.len() + i\n            ys.append(1)\n"
        "    return 1 // (xs.len() == 2 ? 0 : 1)\n\nfn main() -> None:\n    print(f([1, 2], 0))\n",
    ],
    ids=["two_calls", "in_an_option", "two_branches", "list_in_a_list", "whole_list", "object", "spreads", "appends"],
)
def test_the_same_with_and_without_proven_checks(tmp_path: Path, source: str) -> None:
    assert _same(tmp_path, source)[0] != 0
