"""Arguments that a solver found: they run before the made-up cases.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.properties.programs import counterexample, results, run
from tests.verification.solver import needs_z3

pytestmark = [pytest.mark.e2e, E2E_SKIP, needs_z3]

SOURCE = """type Odd = int32 where value % 6 == 5 and value > -9000

pure fn half(x: int32) -> int32:
    ensures result <= 1000000000
    return x // 4

test 'one int64 and its neighbors'(a: int8, b: int64, c: byte):
    assert a != int8(-77) or b != -9000000000000000007 or c != byte(131)

test 'one bool'(a: bool, b: int32):
    assert (a and b == 7654321) != true

test 'a refinement'(a: Odd):
    assert int32(a) != 7654325

test 'the second counterexample'(a: int32):
    assert a != 1234567
    assert a != -7654321

test 'overflow'(a: int32):
    assert a - 3 < a

test 'only the contract allows it'(a: int32):
    assert half(a) != 999999999

test 'holds'(a: int8):
    assert int32(a) * 2 < 255

test 'not modelled'(a: int32, b: string):
    assert b.len() >= 0
"""


def test_what_random_values_do_not_find(tmp_path: Path) -> None:
    without = results(tmp_path, SOURCE, "--cases", "3")
    assert {name for name, result in without.items() if result["status"] == "fail"} <= {"overflow"}
    found = results(tmp_path, SOURCE, "--verify", "--cases", "3")
    assert counterexample(found["one int64 and its neighbors"]) == {
        "a": "-77",
        "b": "-9000000000000000007",
        "c": "byte(131)",
    }
    assert counterexample(found["one bool"]) == {"a": "true", "b": "7654321"}
    assert counterexample(found["a refinement"]) == {"a": "7654325"}
    assert counterexample(found["the second counterexample"]) == {"a": "1234567"}
    assert int(counterexample(found["overflow"])["a"]) == -2147483646  # Shrunk to the nearest one.
    assert all(result["property"]["solved"] for result in found.values() if result["status"] == "fail")
    passed = {name for name, result in found.items() if result["status"] == "pass"}
    assert passed == {"only the contract allows it", "holds", "not modelled"}


def test_the_next_run_starts_with_it(tmp_path: Path) -> None:
    source = "test 'one'(a: int32):\n    assert a != 7654321\n"
    ran = run(tmp_path, source, "--verify", seed=None)
    assert "property failed on a counterexample of the solver\ncounterexample: a = 7654321\n" in ran.stdout
    assert "--filter=one --verify\n" in ran.stdout
    again = results(tmp_path, source, seed=None)["one"]
    assert counterexample(again) == {"a": "7654321"}
    assert (again["property"]["saved"], again["property"]["solved"]) == (True, False)
