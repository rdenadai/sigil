"""Search for the simplest case that still fails, by editing the choices it is made of (SEP-054).

A case is a list of numbers, and generators turn smaller numbers into simpler values. So nothing here knows
about types: a shorter list is simpler, and of two equally long ones the one that is smaller number by number.
"""

from __future__ import annotations

import math
import time
from collections import Counter
from collections.abc import Callable, Sequence

# Runs a list of choices. Returns the choices that the case used if it still fails the same way, else None.
Attempt = Callable[[list[int]], list[int] | None]
# Choices this far apart are tried together; a value rarely takes more of them.
NEIGHBORS = 8


class _Exhausted(Exception):
    """The attempts or the time are used up."""


class _Search:
    def __init__(self, choices: Sequence[int], attempt: Attempt, limit: int, deadline: float) -> None:
        self.best = list(choices)
        self.attempt = attempt
        self.left = limit
        self.shrinks = 0
        self.deadline = deadline
        # A hash of each candidate: the candidates themselves would take gigabytes.
        self.seen = {hash(tuple(choices))}

    def accepts(self, candidate: list[int]) -> bool:
        """Try a candidate and keep it when it is simpler and fails. Every kept one is simpler, so the search ends."""
        if time.monotonic() > self.deadline:
            raise _Exhausted
        if (len(candidate), candidate) >= (len(self.best), self.best) or (key := hash(tuple(candidate))) in self.seen:
            return False
        if self.left == 0:
            raise _Exhausted
        self.left -= 1
        self.seen.add(key)
        used = self.attempt(candidate)
        if used is None or (len(used), used) >= (len(self.best), self.best):
            return False
        self.best = used
        self.shrinks += 1
        return True

    def replace(self, changes: dict[int, int]) -> bool:
        if any(index >= len(self.best) or value < 0 for index, value in changes.items()):
            return False
        candidate = list(self.best)
        for index, value in changes.items():
            candidate[index] = value
        return self.accepts(candidate)

    def run(self) -> None:
        shrinks = -1
        while shrinks != self.shrinks:
            shrinks = self.shrinks
            self.delete_blocks()
            self.clear_blocks()
            self.lower_each()
            self.lower_equal()
            self.swap()
            self.move_between()
            if shrinks == self.shrinks:
                self.delete_elements()

    def delete_blocks(self) -> None:
        size = len(self.best) // 2
        while size > 0:
            start = len(self.best) - size
            while start >= 0:
                rest = self.best[:start] + self.best[start + size :]
                if not self.accepts(rest):
                    # The number before the block may be the count of what it holds.
                    if start > 0 and rest[start - 1] > 0:
                        rest[start - 1] -= 1
                        self.accepts(rest)
                    start -= 1 if size <= NEIGHBORS else size // 2
                start = min(start, len(self.best) - size)
            size = size - 1 if size <= NEIGHBORS else size // 2

    def delete_elements(self) -> None:
        """Remove one element anywhere behind the count that announces it."""
        for index in range(len(self.best)):
            for size in range(1, 5):
                start = index + 1 + size
                while index < len(self.best) and self.best[index] > 0 and start + size <= len(self.best):
                    rest = self.best[:start] + self.best[start + size :]
                    rest[index] -= 1
                    if not self.accepts(rest):
                        start += size

    def clear_blocks(self) -> None:
        for size in (NEIGHBORS, 4, 2):
            for start in range(len(self.best) - size, -1, -size):
                self.replace({index: 0 for index in range(start, start + size)})

    def lower_each(self) -> None:
        for index in range(len(self.best) - 1, -1, -1):
            if index < len(self.best):
                self.lower([index])

    def lower_equal(self) -> None:
        """Lower equal numbers together: a case may need two equal values."""
        repeated = [value for value, count in Counter(self.best).items() if value > 0 and count > 1]
        for value in sorted(repeated, reverse=True):
            places = [index for index, choice in enumerate(self.best) if choice == value]
            if len(places) > 1:
                self.lower(places)

    def lower(self, places: list[int]) -> None:
        """Find the smallest number that still fails at every one of the places."""

        def fails(value: int) -> bool:
            return self.replace(dict.fromkeys(places, value))

        value = self.best[places[0]]
        if value == 0 or fails(0) or fails(1) or fails(2):
            return
        # Odd and even choices stand for the two signs of an integer, so the search keeps to one of them.
        low, high = value % 2, value
        while high - low > 2:
            middle = low + (high - low) // 4 * 2
            if middle == low:
                break
            if fails(middle):
                high = middle
            else:
                low = middle
        fails(high - 1)

    def swap(self) -> None:
        """Put a smaller number first."""
        for start in range(len(self.best)):
            for other in range(start + 1, start + 1 + NEIGHBORS):
                if other < len(self.best) and self.best[start] > self.best[other]:
                    self.replace({start: self.best[other], other: self.best[start]})

    def move_between(self) -> None:
        """Lower one number and raise a later one as much, for a case that needs their sum."""
        for start in range(len(self.best)):
            for other in range(start + 1, start + 1 + NEIGHBORS):
                if other >= len(self.best) or self.best[start] == 0 or self.best[other] == 0:
                    continue
                step = self.best[start]
                while step > 0 and other < len(self.best):
                    if step > self.best[start] or not self.replace(
                        {start: self.best[start] - step, other: self.best[other] + step}
                    ):
                        step //= 2


def shrink(choices: Sequence[int], attempt: Attempt, limit: int, deadline: float = math.inf) -> tuple[list[int], int]:
    """Return the simplest choices found, and how many times they got simpler.

    The search stops after `limit` attempts, or when `time.monotonic()` passes `deadline`.
    """
    search = _Search(choices, attempt, limit, deadline)
    try:
        search.run()
    except _Exhausted:
        pass
    return search.best, search.shrinks


__all__ = ["Attempt", "shrink"]
