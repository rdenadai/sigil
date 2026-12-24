"""Run a property test: many cases in one process, then the search for a small counterexample (SEP-054)."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.properties.process import (
    CASE_SECONDS,
    PASSED,
    Ending,
    PropertyProcess,
    ending_with_its_cases,
    property_process,
)
from src.properties.shrink import shrink

DEFAULT_CASES = 100
DEFAULT_SHRINKS = 1000
# How long all attempts to shrink one failure may take together, and the least time each of them gets.
SHRINK_SECONDS = 60
ATTEMPT_SECONDS = 1
# A case with this many choices is not shrunk or saved. The runtime records no more; see MOST_RECORDED in choices.c.
MOST_CHOICES = 1 << 16


@dataclass(frozen=True, slots=True)
class PropertySettings:
    seed: int
    cases: int = DEFAULT_CASES
    max_shrinks: int = DEFAULT_SHRINKS
    # Whether counterexamples of earlier runs go first; not with a seed that the user chose.
    replay_saved: bool = True


@dataclass(slots=True)
class PropertyReport:
    seed: int
    cases: int
    shrinks: int = 0
    counterexample: dict[str, str] | None = None
    flaky: bool = False
    saved: bool = False
    # Whether the arguments came from the solver, with `--verify`.
    solved: bool = False
    too_large: bool = False
    no_value: bool = False
    choices: list[int] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "cases": self.cases,
            "shrinks": self.shrinks,
            "counterexample": self.counterexample,
            "flaky": self.flaky,
            "saved": self.saved,
            "solved": self.solved,
        }

    def lines(self, reproduce: str) -> list[str]:
        """The text report of a failure."""
        count = f"{self.cases} case{'' if self.cases == 1 else 's'}"
        if self.flaky:
            found = [
                f"flaky: case {self.cases} failed, and passed when it ran again alone",
                "it may depend on the cases before it, or on something outside the test",
            ]
        elif self.no_value:
            found = [
                f"could not generate valid values for case {self.cases}",
                "give the parameter a generator, as in `port: Port from ports()`",
            ]
        elif self.saved:
            found = ["property failed on the counterexample saved by an earlier run"]
        elif self.solved:
            found = ["property failed on a counterexample of the solver"]
        elif self.too_large:
            found = [f"property failed after {count}; the case is too large to shrink"]
        elif self.counterexample is None:
            found = [f"property failed after {count}"]
        else:
            times = f"{self.shrinks} time{'' if self.shrinks == 1 else 's'}"
            found = [f"property failed after {count}, shrunk {times}"]
        for index, (name, value) in enumerate((self.counterexample or {}).items()):
            found.append(f"{'counterexample:' if index == 0 else ' ' * 15} {name} = {value}")
        return [*found, f"reproduce: {reproduce}"]


def run_property(
    executable: Path,
    test: int,
    name: str,
    settings: PropertySettings,
    seconds: float,
    *,
    failures: Path,
    capture: bool,
    suggested: Sequence[list[int]] = (),
) -> tuple[Ending, PropertyReport]:
    """Run the cases of one test; a failure comes back as its simplest case, with the output of that case.

    `suggested` has arguments with which the test may fail. They run before the made-up cases.
    """
    process, folder = property_process(executable, test)
    saved = _SavedFailures(failures, name)
    with ending_with_its_cases(), folder:
        known = saved.load() if settings.replay_saved else None
        if known is not None:
            seed, case, choices = known
            ending = process.replay(choices, CASE_SECONDS)
            if not ending.passed and ending.choices is not None:
                ending, report = _shrunk(process, ending, PropertyReport(seed, case, saved=True), settings)
                if not report.flaky:
                    saved.store(report)
                    return ending, report
            saved.forget()
        for arguments in suggested:
            ending = process.try_arguments(arguments, CASE_SECONDS)
            if not ending.passed and ending.choices:
                ending, report = _shrunk(process, ending, PropertyReport(settings.seed, 1, solved=True), settings)
                if not report.flaky:
                    saved.store(report)
                    return ending, report
        ending = process.run_cases(settings.seed, 0, settings.cases, seconds, capture=capture)
        if ending.passed:
            return ending, PropertyReport(settings.seed, settings.cases)
        if ending.case is None or ending.case == PASSED:
            # It failed outside the cases: in the initializer of a module, or after the last one.
            return ending, PropertyReport(settings.seed, 0 if ending.case is None else settings.cases)
        report = PropertyReport(settings.seed, ending.case + 1, no_value=not ending.has_value)
        if report.no_value:
            return ending, report
        alone = process.run_cases(settings.seed, ending.case, 1, CASE_SECONDS, show=True)
        if alone.passed:
            # A slow property that ran out of time is not a flaky one: the case is only where it stopped.
            report.flaky = ending.exit is not None
            return ending, report
        if len(alone.choices or []) >= MOST_CHOICES:
            # Its choices are not all recorded, so only the seed can make it again.
            report.too_large, report.counterexample = True, alone.shown
            return alone, report
        ending, report = _shrunk(process, alone, report, settings)
        if not report.flaky:
            saved.store(report)
        return ending, report


def _shrunk(
    process: PropertyProcess, failure: Ending, report: PropertyReport, settings: PropertySettings
) -> tuple[Ending, PropertyReport]:
    """Shrink a failure, then run the result once more to show its arguments and its output."""
    kind = failure.kind
    end = time.monotonic() + SHRINK_SECONDS
    limit = float(ATTEMPT_SECONDS) if failure.exit is None else ATTEMPT_SECONDS + 4 * failure.seconds

    def attempt(choices: list[int]) -> list[int] | None:
        # A case that hangs always needs the whole limit; any other one ends with the budget.
        seconds = limit if failure.exit is None else min(limit, max(end - time.monotonic(), 0))
        ending = process.replay(choices, seconds)
        return ending.choices if not ending.passed and ending.kind == kind else None

    original = failure.choices or []
    choices, report.shrinks = shrink(original, attempt, settings.max_shrinks, end)
    for found in (choices, original):
        ending = process.replay(found, 2 * limit, show=True)
        if not ending.passed and ending.kind == kind:
            report.choices = found
            report.counterexample = ending.shown or {}
            return ending, report
        report.shrinks = 0
    report.flaky = True
    return failure, report


class _SavedFailures:
    """The counterexample of the last failing run of each property, in the file `path`."""

    def __init__(self, path: Path, name: str) -> None:
        self.path = path
        self.name = name

    def _read(self) -> dict[str, Any]:
        try:
            saved = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    def load(self) -> tuple[int, int, list[int]] | None:
        try:
            entry = self._read()[self.name]
            seed, case, choices = int(entry["seed"]), int(entry["case"]), [int(choice) for choice in entry["choices"]]
        except (KeyError, TypeError, ValueError):
            return None
        is_valid = len(choices) < MOST_CHOICES and all(0 <= choice <= PASSED for choice in choices)
        return (seed, case, choices) if is_valid else None

    def store(self, report: PropertyReport) -> None:
        entry = {"seed": report.seed, "case": report.cases, "choices": report.choices}
        self._write({**self._read(), self.name: entry})

    def forget(self) -> None:
        self._write({name: entry for name, entry in self._read().items() if name != self.name})

    def _write(self, saved: dict[str, Any]) -> None:
        if self.path.is_symlink():
            return
        if saved:
            self.path.write_text(json.dumps(saved, indent=1) + "\n")
        else:
            self.path.unlink(missing_ok=True)


__all__ = ["DEFAULT_CASES", "DEFAULT_SHRINKS", "PropertyReport", "PropertySettings", "run_property"]
