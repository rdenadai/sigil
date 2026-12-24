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

pure fn mk(n: int32) -> list[int32]:
    ensures result.len() == 1
    return [n]

pure fn maybe(n: int32) -> Option[list[int32]]:
    ensures result is not None
    return [n]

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
    ("source", "shown"),
    [
        (  # Each call makes a list of its own.
            LISTS + "fn f(n: int32) -> int32:\n    requires n > 0\n    let a = mk(n)\n    cut(a)\n    let b = mk(n)\n"
            "    return a.get(0) + b.get(0)\n\nfn main() -> None:\n    print(f(4))\n",
            None,
        ),
        (
            LISTS + "fn f(n: int32) -> int32:\n    requires n > 0\n    let a = maybe(n) ?? [n]\n    cut(a)\n"
            "    let b = maybe(n) ?? [n]\n    return a.get(0) + b.get(0)\n\nfn main() -> None:\n    print(f(4))\n",
            None,
        ),
        (  # The two branches make their own.
            LISTS + "fn f(n: int32) -> int32:\n    requires n > 0\n    let s = 0\n    if n > 3:\n"
            "        s := mk(3).get(0)\n    else:\n        let a = mk(3)\n        cut(a)\n        s := a.get(0)\n"
            "    return s\n\nfn main() -> None:\n    print(f(4))\n    print(f(1))\n",
            None,
        ),
    ],
    ids=["two_calls", "in_an_option", "two_branches"],
)
def test_the_same_with_and_without_proven_checks(tmp_path: Path, source: str, shown: str | None) -> None:
    status, printed = _same(tmp_path, source)
    assert (status, printed) == (0, shown) if shown is not None else status != 0
