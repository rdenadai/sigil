"""The search for a simple counterexample, on generators written in Python.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

from __future__ import annotations

import random
import time
import tracemalloc
from collections.abc import Callable
from typing import Any

import pytest

from src.properties.shrink import shrink


class Drawn:
    """Reads choices like the runtime does: a number is lowered to its limit, and no more are read than given."""

    def __init__(self, choices: list[int]) -> None:
        self.choices = choices
        self.used: list[int] = []

    def next(self, last: int) -> int:
        if len(self.used) == len(self.choices):
            raise IndexError
        self.used.append(min(self.choices[len(self.used)], last))
        return self.used[-1]

    def integer(self) -> int:
        choice = self.next(2**64 - 1)
        return (choice + 1) // 2 if choice % 2 else -(choice // 2)

    def integers(self) -> list[int]:
        """A list that asks before each element, as the builtin generators do."""
        items = []
        while self.next(1):
            items.append(self.integer())
        return items

    def counted(self) -> list[int]:
        """A list that draws its size first, as std.language.testing.list_of does."""
        return [self.integer() for _ in range(self.next(100))]


def smallest(make: Callable[[Drawn], Any], fails: Callable[[Any], bool], choices: list[int], limit: int = 5000) -> Any:
    """Shrink the choices of a failing case and return the value they make."""

    def attempt(candidate: list[int]) -> list[int] | None:
        drawn = Drawn(candidate)
        try:
            return drawn.used if fails(make(drawn)) else None
        except IndexError:
            return None

    assert attempt(choices) is not None
    found, _ = shrink(choices, attempt, limit)
    assert attempt(found) == found
    return make(Drawn(found))


def encoded(number: int) -> int:
    return 2 * number - 1 if number > 0 else -2 * number


ITEMS = [913, -5, 77, 77, 0, 12, -40000, 3]
FLAGGED = [word for item in ITEMS for word in (1, encoded(item))] + [0]
COUNTED = [len(ITEMS), *map(encoded, ITEMS)]


@pytest.mark.parametrize(("make", "choices"), [(Drawn.integers, FLAGGED), (Drawn.counted, COUNTED)])
@pytest.mark.parametrize(
    ("fails", "expected"),
    [
        (lambda items: items != items[::-1], [0, 1]),
        # Both are as small as a case can be: the order of simplicity puts 1 before -1.
        (lambda items: items != sorted(items), ([1, 0], [0, -1])),
        (lambda items: len(items) != len(set(items)), [0, 0]),
        (lambda items: any(item >= 500 for item in items), [500]),
        (lambda items: any(item < -300 for item in items), [-301]),
        (lambda items: len(items) > 3, [0, 0, 0, 0]),
        (lambda items: 12 in items, [12]),
    ],
)
def test_lists_shrink_to_the_smallest_case(make, choices, fails, expected) -> None:
    found = smallest(make, fails, choices)
    assert found in expected if isinstance(expected, tuple) else found == expected


def test_two_numbers_that_need_a_sum_shrink_together() -> None:
    def pair(drawn: Drawn) -> tuple[int, int]:
        return drawn.integer(), drawn.integer()

    found = smallest(pair, lambda pair: pair[0] + pair[1] >= 1000, [encoded(4321), encoded(98765)])
    assert found == (0, 1000)


def test_a_search_ends_and_counts_its_attempts() -> None:
    attempts = 0

    def attempt(candidate: list[int]) -> list[int] | None:
        nonlocal attempts
        attempts += 1
        return candidate if attempts % 3 and len(candidate) > 100 else None

    choices = [random.Random(1).getrandbits(64) for _ in range(300)]
    found, shrinks = shrink(choices, attempt, 200)
    assert attempts == 200 and 0 < shrinks < 200 and len(found) < len(choices)
    # Even when everything fails, each kept case is simpler than the last one.
    assert shrink(choices, lambda candidate: candidate, 100_000)[0] == []
    assert shrink(choices, attempt, 0) == (choices, 0)


def test_a_search_ends_at_its_deadline() -> None:
    # Each attempt is refused at once, as after a budget that is used up. Numbers that all differ cost the most.
    choices = [random.Random(2).getrandbits(64) for _ in range(20_000)]
    started = time.monotonic()
    shrink(choices, lambda candidate: None, 10**9, started + 0.2)
    assert time.monotonic() - started < 2


def test_a_search_does_not_keep_its_candidates() -> None:
    choices = list(range(1, 20_001))
    tracemalloc.start()
    try:
        shrink(choices, lambda candidate: None, 500)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 5_000_000
