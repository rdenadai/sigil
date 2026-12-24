"""Functions with contracts do the same without their proven clauses, for all their arguments.

Each program runs with and without `--verify=remove`. The values must be the same, and also the reason of each stop, with
the clause, its caller, and its place.

Coverage program: docs/examples/04-expert/30c-recursion-contracts.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.verification import Request, verify
from tests.e2e.native_harness import E2E_SKIP, asan_binary, compile_program, run_asan_binary
from tests.e2e.verification.test_exact_operations import Functions, _program, _run_natively
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = [pytest.mark.e2e, needs_z3, E2E_SKIP]

OTHERS = """type Small = int8 where -50 <= value <= 50
type Quotient = int32 where 100 // value > 1

pure fn half(n: int8) -> int8:
    requires n >= 0
    ensures 0 <= result <= n
    return n // 2

pure fn positive(n: int8) -> int8:
    ensures result > 0
    return n

pure fn gcd(a: int8, b: int8) -> int8:
    requires a >= 0 and b >= 0
    ensures 0 <= result <= max(a, b)
    decreases b
    return b == 0 ? a : gcd(b, a % b)

pure fn walk(n: int8, by: int8) -> int32:
    requires n > -100
    decreases n
    return n == 0 ? 0 : 1 + walk(n - by, by)

pure fn ping(n: int8) -> bool:
    requires n >= 0
    ensures result == (n % 2 == 0)
    decreases n
    return n == 0 or pong(n - 1)

pure fn pong(n: int8) -> bool:
    requires n >= 0
    ensures result == (n % 2 == 1)
    decreases n
    return n == 77 or n > 0 and ping(n - 1)

pure fn spin(n: int8) -> int8:
    ensures result == 3
    let i = n
    loop i > 3:
        invariant i >= 0
        i -= 1
    return i

"""

TWO = ["int8", "int8"]
# Each body, and how many checks go without a proof of the functions in OTHERS.
CASES: dict[str, tuple[str, int]] = {
    # The calls run the same function, and only the last one keeps its `requires`.
    "one_call_of_two": ("return b > 0 and half(b) > 9 ? half(b) : half(a)", 2),
    "ensures": ("ensures result >= a or a > 9\n    return a > 9 ? b : a > b ? a : b", 1),
    "ensures_that_fails": ("ensures result >= a\n    return b", 0),
    # `positive` can stop, so a proof that rests on its contract may not take the call away.
    "a_clause_that_stops": ("ensures positive(a) > 0\n    return b", 0),
    "an_assert_that_stops": ("assert positive(a) > 0\n    return b", 1),
    "an_assert_that_changes": ("let c = b\n    assert (c := a // 2) >= -64\n    return c", 3),
    "an_assert": ("if a > b:\n        assert b != 127\n        assert a != 100\n        return 1\n    return 0", 1),
    "a_conversion": ("let c: Small = Small(a % 50)\n    return c + int8(Small(b))", 2),
    # The division in the condition of the type has no proof for `b`, and is the same code for the other value.
    "a_condition_that_stops": ("return a == 0 ? int8(Quotient(b)) : int8(Quotient(a > 0 ? 7 : 3))", 0),
    "a_loop": (
        "let c = 0\n    for i in 0..int32(half(b > 0 ? b : 0)):\n        invariant 0 <= c <= i\n        invariant c != 40\n"
        "        c += i % 2\n    return int8(c)",
        4,
    ),
    "a_loop_that_grows": (
        "let i = int32(a)\n    loop i != int32(b):\n        decreases int32(b) - i\n        i += 1\n    return 1",
        0,
    ),
    "recursion": ("return gcd(half(a >= 0 ? a : 0), b >= 0 ? b : 7)", 2),
    "recursion_that_grows": ("return a > -100 ? int8(walk(a, b)) : 0", 1),
    "mutual_recursion": ("return ping(a) ? 1 : 0", 0),
    # Nothing shows that it ends, so it keeps every clause, and so does its caller.
    "a_loop_without_end": ("ensures result == 3\n    return a == b ? spin(3) : 3", 0),
    "a_contradiction": ("requires a > 3 and a < 3\n    ensures result == 9\n    return half(a)", 0),
}


def _functions(names: list[str]) -> Functions:
    return {name: (TWO, "int8", CASES[name][0]) for name in names}


def test_clauses_that_are_not_proven_stop_the_program_as_before(tmp_path: Path) -> None:
    functions = _functions(list(CASES))
    expected, _ = _run_natively(tmp_path, functions, others=OTHERS)
    stops = (tmp_path / "stops.txt").read_bytes()
    assert sum(None in values for values in expected.values()) > 9
    assert stops.count(b"contract violated: requires n >= 0\n") > 128 * 256
    found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize", others=OTHERS)
    assert [name for name in functions if found[name] != expected[name]] == []
    assert (tmp_path / "stops.txt").read_bytes() == stops
    assert "removed " in said


def _removed(tmp_path: Path, functions: Functions) -> int:
    removed = verify(*analyze(tmp_path, _program(functions, OTHERS)), Request(removes=True)).removed
    assert removed is not None
    return removed


@pytest.fixture(scope="module")
def of_others(tmp_path_factory: pytest.TempPathFactory) -> int:
    return _removed(tmp_path_factory.mktemp("others"), {})


@pytest.mark.parametrize("name", CASES)
def test_only_proven_clauses_are_removed(tmp_path: Path, of_others: int, name: str) -> None:
    assert _removed(tmp_path, _functions([name])) - of_others == CASES[name][1]


def test_a_call_without_its_requires_releases_its_values(tmp_path: Path) -> None:
    source = """enum Shape:
    Point
    Held { inner: Option[Shape], size: int32 }

pure fn grown(shape: Shape, by: int32) -> Shape:
    requires 0 <= by < 9
    ensures result != Shape.Point
    return match shape:
        Held { inner, size } if size < 100 => Shape.Held { inner: inner, size: size + by }
        _ => Shape.Held { inner: shape, size: by }

pure fn deep(shape: Shape, n: int32) -> Shape:
    requires n >= 0
    decreases n
    return n == 0 ? shape : deep(grown(shape, 4), n - 1)

fn main() -> None:
    print(match deep(Shape.Point, 60):
        Held { size } => size
        _ => 0)
"""
    path = tmp_path / "program.sl"
    path.write_text(source)
    built = compile_program(path, tmp_path, "--verify=remove")
    assert built.returncode == 0, built.stderr
    code = tmp_path / "program.ll"
    # Only `main` calls the function with its checks.
    assert "deep$contract$again" not in code.read_text().partition("deep$contract$body")[2].partition("\n}")[0]
    checked = run_asan_binary(asan_binary(tmp_path, code))
    assert (checked.returncode, checked.stdout) == (0, "40\n"), checked.stderr
