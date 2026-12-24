"""What verification knows of a loop: its invariant, whatever it does not change, and the test that ended it.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.verification import Report, verify
from src.verification.solver import find_solver
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3

MIDDLE = "it is from a state in the middle of the loop, which may never occur; a stronger invariant can exclude it"
AFTER = "it is from a state after a loop, which may never occur; a stronger invariant can exclude it"


def _verify(tmp_path: Path, source: str) -> Report:
    return verify(*analyze(tmp_path, source))


@pytest.mark.parametrize(
    ("source", "summary"),
    [
        (
            """pure fn triangle(n: int32) -> int64:
    requires n >= 0
    ensures result == int64(n) * (int64(n) + 1) // 2
    let total: int64 = 0
    let i = 0
    loop i < n:
        invariant 0 <= i <= n
        invariant total == int64(i) * (int64(i) + 1) // 2
        decreases n - i
        i += 1
        total += int64(i)
    return total
""",
            "1 function(s)",
        ),
        # The variable of a range is the value of the next iteration, also at a `continue`.
        (
            """pure fn below(n: int32) -> int32:
    requires 0 <= n <= 1000
    ensures result == n * (n - 1) // 2
    let total = 0
    for i in 0..n:
        invariant total == i * (i - 1) // 2
        total += i
        if i == 3:
            continue
    return total
""",
            "1 function(s)",
        ),
        # A range that counts down, and one that ends with the last value of its type.
        (
            """pure fn count(a: byte, b: byte) -> int32:
    ensures 1 <= result <= 256
    let c = 0
    for i in a..=b:
        invariant a <= b ? c == int32(i) - int32(a) : c == int32(a) - int32(i)
        c += 1
    return c
""",
            "1 function(s)",
        ),
        (
            """pure fn square(n: int32) -> int32:
    requires 0 <= n <= 100
    ensures result == n * n
    let t = 0
    for i in 0..n:
        invariant t == i * n
        for j in 0..n:
            invariant t == i * n + j
            t += 1
    return t
""",
            "1 function(s)",
        ),
        # After a `break`: the invariant at the start of that iteration, and the way to the `break`.
        (
            """pure fn leaves(n: int32) -> int32:
    requires 0 < n < 100
    ensures result == n + 1
    let i = 0
    loop:
        invariant 0 <= i <= n
        i += 1
        if i > n:
            break
    return i
""",
            "1 function(s) (1 only if the loops end)",
        ),
        # A `return` out of a loop, and one in it that is the only way out.
        (
            """pure fn first(n: int32, d: int32) -> int32:
    requires n > 0 and d > 0
    ensures 0 <= result < n
    for i in 0..n:
        if i % d == 3:
            return i
    return 0

pure fn only(n: int32) -> int32:
    requires n > 0
    ensures result == n
    let i = 0
    loop:
        invariant 0 <= i <= n
        decreases n - i
        if i == n:
            return i
        i += 1
    return 0
""",
            "2 function(s)",
        ),
        # Without an invariant: what the loop does not change, and the type of what it does.
        (
            """type Port = int32 where 1 <= value <= 65535

pure fn kept(n: int32) -> int32:
    requires n < 5
    ensures 2 <= result - n <= 65536
    requires n > -5
    let k = 0
    let p: Port = 80
    loop k < 100:
        k += 1
        p := 443
    return n + p + 1
""",
            "1 function(s) (1 only if the loops end)",
        ),
        # The loop of a function without a contract is followed at its call, which may not come back.
        (
            """fn forever() -> None:
    loop:
        let i = 0

fn user(n: int32) -> int32:
    requires n == 1
    forever()
    return 1 // (n - 1)
""",
            "1 function(s) (1 only if the loops end)",
        ),
        # A variable with cases.
        (
            """pure fn last(n: int8) -> int32:
    ensures result == 0 or n > 0
    let found: Option[int32] = None
    for i in 0..n:
        invariant found is None or n > 0 or i < 0
        if n > 0:
            found := i
    return n > 0 ? found ?? 1 : 0
""",
            "1 function(s)",
        ),
    ],
)
def test_proven(tmp_path: Path, source: str, summary: str) -> None:
    report = _verify(tmp_path, source)
    assert [(item.message, item.line, item.note) for item in report.findings] == []
    assert report.summary == f"verified {summary}, 0 not proven, 0 not verified"


def test_a_measure_that_needs_a_remainder(tmp_path: Path) -> None:
    """z3 4.8.12, the version of Debian, may reach its limit here. It must then say so, and nothing else."""
    source = """pure fn gcd(a: int32, b: int32) -> int32:
    requires a > 0 and b > 0
    ensures result > 0
    let x = a
    let y = b
    loop y != 0:
        invariant x > 0 and y >= 0
        decreases y
        let r = x % y
        x := y
        y := r
    return x
"""
    report = _verify(tmp_path, source)
    if find_solver()[1].startswith("4."):
        assert {item.note for item in report.findings} <= {"it reached its resource limit"}
    else:
        assert report.findings == []
        assert report.summary == "verified 1 function(s), 0 not proven, 0 not verified"


@pytest.mark.parametrize(
    ("body", "message", "line", "note"),
    [
        (
            "    let i = 0\n    loop i < n:\n        invariant i > 0\n        i := 5\n    return i\n",
            "`invariant i > 0` holds before the loop",
            4,
            "counterexample: n = ",
        ),
        (
            "    let i = 0\n    loop i < 9:\n        invariant i < 9\n        i += 1\n    return i\n",
            "`invariant i < 9` holds after each iteration",
            4,
            f"counterexample: n = 0; in the loop i = 8; {MIDDLE}",
        ),
        (
            "    let i = 0\n    loop i < 9:\n        decreases 9 - i\n        assert i >= 0\n    return i\n",
            "the value of `decreases 9 - i` gets smaller in each iteration",
            4,
            None,
        ),
        (
            "    let i = 0\n    loop i < 9:\n        invariant 0 <= i <= 9\n        decreases 5 - i\n        i += 1\n    return i\n",
            "the value of `decreases 5 - i` is at least 0 when an iteration starts",
            5,
            None,
        ),
        (
            "    let i = 0\n    loop i < 9:\n        i += 1\n    assert i == 9\n    return i\n",
            "`assert i == 9` holds",
            5,
            AFTER,
        ),
        # A `continue` has to keep the invariant too, and a `break` does not give the negated test.
        (
            "    let c = 0\n    for i in 0..9:\n        invariant c == i\n        if i == 7:\n            continue\n"
            "        c += 1\n    return c\n",
            "`invariant c == i` holds after each iteration",
            4,
            f"counterexample: n = 0; in the loop c = 7, i = 7; {MIDDLE}",
        ),
        (
            "    let i = 0\n    loop i < 9:\n        invariant 0 <= i <= 9\n        if i == 4:\n            break\n"
            "        i += 1\n    assert i == 9\n    return i\n",
            "`assert i == 9` holds",
            8,
            f"counterexample: n = 0; in the loop i = 4; {AFTER}",
        ),
    ],
)
def test_refuted(tmp_path: Path, body: str, message: str, line: int, note: str | None) -> None:
    source = f"pure fn f(n: int32) -> int32:\n{body}"
    found = [item for item in _verify(tmp_path, source).findings if message in item.message]
    assert [(item.code, item.line) for item in found] == [("E0425", line)], source
    assert (note or "") in found[0].note


def test_a_failed_invariant_is_not_hidden_by_what_follows_from_it(tmp_path: Path) -> None:
    source = """pure fn f(n: int32) -> int32:
    ensures result == 1
    loop n > 0:
        invariant false
        assert n > 0
    return 0
"""
    report = _verify(tmp_path, source)
    assert (report.proven, report.unproven) == (0, 1)


def test_a_condition_can_use_a_loop_only_when_it_ends(tmp_path: Path) -> None:
    source = """pure fn up(n: int32) -> int32:
    ensures result >= 0
    let i = 0
    loop i < 9:
        invariant 0 <= i <= 9
        decreases 9 - i
        i += 1
    return i

pure fn user(n: int32) -> int32:
    ensures up(n) >= 0
    return n
"""
    assert _verify(tmp_path, source).findings == []
    (found,) = _verify(tmp_path, source.replace("        decreases 9 - i\n", "")).findings
    assert (found.code, found.message) == (
        "E0427",
        "'user' is not verified: it uses 'up' in a condition, which may not end",
    )


@pytest.mark.parametrize(
    ("value", "summary"),
    [
        ("first == second ? 1 : 2", "1 function(s) (1 only if the loops end), 0 not proven, 1 not verified"),
        ("n in first ? 1 : 2", "1 function(s) (1 only if the loops end), 0 not proven, 1 not verified"),
        ("n == 1 ? 1 : 2", "2 function(s), 0 not proven, 0 not verified"),
    ],
)
def test_a_comparison_of_objects_may_not_end(tmp_path: Path, value: str, summary: str) -> None:
    # Coverage program: docs/examples/03-advanced/16f-equality-and-hashing.sl
    source = f"""class Endless:
    pub fn equals(self, other: Endless) -> bool:
        loop:
            print('.')
        return true

    pub fn contains(self, item: int32) -> bool:
        return self == self

let first = Endless()
let second = Endless()

fn same(n: int32) -> int32:
    ensures result > 0
    return {value}

fn user(n: int32) -> int32:
    ensures result > 0
    return same(n)
"""
    assert _verify(tmp_path, source).summary == f"verified {summary}"


SPIN = """pure fn spin(n: int32) -> int32:
    ensures result == 7
    let i = n
    loop i == 0:
        i := i
    return 7

"""


def test_the_body_of_a_function_with_a_contract_is_not_a_condition(tmp_path: Path) -> None:
    source = (
        SPIN
        + """pure fn g(n: int32) -> int32:
    requires n > 0
    ensures result == 7
    return spin(n)

pure fn plain(n: int32) -> int32:
    return spin(n)
"""
    )
    report = _verify(tmp_path, source)
    assert report.findings == []
    # Whoever calls it does not end either when it does not.
    assert report.summary == "verified 3 function(s) (3 only if the loops end), 0 not proven, 0 not verified"
    (found,) = _verify(
        tmp_path, SPIN + "pure fn g(n: int32) -> int32:\n    requires spin(n) == 7\n    return n\n"
    ).findings
    assert found.message == "'g' is not verified: it uses 'spin' in a condition, which may not end"
