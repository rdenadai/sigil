"""Processor time for tests that bound a cost: other jobs on the machine change it much less than wall time."""

import resource
from collections.abc import Callable


def cpu_seconds() -> float:
    """Processor time so far of this process and of the children that it waited for, with their own children."""
    usages = map(resource.getrusage, (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))
    return sum(usage.ru_utime + usage.ru_stime for usage in usages)


def cheapest(measure: Callable[[], float], limit: float) -> float:
    """Return the first cost below the limit, or the lowest of three.

    A busy machine also makes the processor slower, but rarely for every run. A defect is in each of them.
    """
    costs = [measure()]
    while costs[-1] >= limit and len(costs) < 3:
        costs.append(measure())
    return min(costs)
