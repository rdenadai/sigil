"""A narrowing stops the program exactly when the value does not fit, and `--verify` proves exactly that it fits.

Only the compiler written in Sigil checks a narrowing to `int8` or `int32` (SEP-008). The Python reference wraps, and
the model of its verifier with it, so `test_exact_operations.py` leaves these pairs to this file.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.verification.script import limits
from tests.e2e.native_harness import E2E_SKIP, NATIVE_ONLY
from tests.e2e.verification.test_exact_operations import KINDS, _all, _run_natively
from tests.verification.solver import needs_z3

pytestmark = [pytest.mark.e2e, E2E_SKIP, NATIVE_ONLY]

PAIRS = [
    ("byte", "int8"),
    ("int32", "int8"),
    ("int64", "int8"),
    ("int64", "int32"),
    ("int8", "byte"),
    ("int32", "byte"),
    ("int64", "byte"),
]


def _bounds(source: str, target: str) -> tuple[int, int]:
    """The values of the source that the target holds."""
    return (
        max(limits(KINDS[source])[0], limits(KINDS[target])[0]),
        min(limits(KINDS[source])[1], limits(KINDS[target])[1]),
    )


def _required(source: str, low: int, high: int) -> str:
    return f"byte({low}) <= a <= byte({high})" if source == "byte" else f"{low} <= a <= {high}"


def _expected(source: str, target: str, allowed: tuple[int, int]) -> list[int | None]:
    low, high = _bounds(source, target)
    # Outside `requires` the program stops too.
    return [value if max(low, allowed[0]) <= value <= min(high, allowed[1]) else None for value in _all(source)]


@pytest.mark.parametrize(("source", "target"), PAIRS)
def test_a_narrowing_stops_where_the_value_does_not_fit(tmp_path: Path, source: str, target: str) -> None:
    functions = {"narrowed": ([source], target, f"return {target}(a)")}
    found, _ = _run_natively(tmp_path, functions, others="", word="fn")

    assert found["narrowed"] == _expected(source, target, limits(KINDS[source]))


@needs_z3
@pytest.mark.parametrize(("source", "target"), PAIRS)
def test_only_a_narrowing_that_fits_is_proven(tmp_path: Path, source: str, target: str) -> None:
    low, high = _bounds(source, target)
    lowest, highest = limits(KINDS[source])
    # The exact range, and one value more on each side that the source has.
    ranges = {"fits": (low, high)}
    if low > lowest:
        ranges["below"] = (low - 1, high)
    if high < highest:
        ranges["above"] = (low, high + 1)
    assert len(ranges) > 1
    for name, allowed in ranges.items():
        folder = tmp_path / name
        folder.mkdir()
        body = f"requires {_required(source, *allowed)}\n    return {target}(a)"

        found, said = _run_natively(folder, {name: ([source], target, body)}, "--verify=remove", others="")

        assert found[name] == _expected(source, target, allowed), name
        assert (f"this value fits {target}" in said) == (name != "fits"), said
