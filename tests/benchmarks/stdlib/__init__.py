"""The stdlib workloads of #701, #700 and #710: each operation, its program, and what Python says it must print."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import documents, response, text, values

# What a program prints for its inputs, once, and the value that one operation on each input adds to the total.
Reference = tuple[list[str], list[int]]


@dataclass(frozen=True)
class Case:
    program: str
    # What the program gets before the count
    arguments: tuple[str, ...]
    reference: Callable[[], Reference]
    # The operations of one measured run
    count: int

    def expected(self, count: int) -> str:
        """The whole standard output after `count` operations."""
        shown, weights = self.reference()
        rounds, rest = divmod(count, len(weights))
        total = rounds * sum(weights) + sum(weights[:rest])
        return "".join(f"{line}\n" for line in [*shown, str(total)])


CASES: dict[str, Case] = {
    name: Case(program.__name__.rsplit(".", 1)[1], arguments, reference, count)
    for program in (documents, values, text, response)
    for name, (arguments, reference, count) in program.CASES.items()
}
