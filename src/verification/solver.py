"""The solver: z3 or cvc5, a program of its own that reads SMT-LIB 2 from its standard input."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from shutil import which

# What a solver counts instead of time, so that a slow machine proves the same facts as a fast one. An editor waits for
# `--check`, so it gets less, and the answers that a build saved.
BUILD_RESOURCES = 10_000_000
CHECK_RESOURCES = 1_000_000
# Only a safety net: no obligation should get here before it has used its resources.
SECONDS = 120
_VALUE = re.compile(r"\((\w+) (#x[0-9a-f]+|#b[01]+|true|false|\d+|\(- \d+\))\)")
_WORDS = {"true": 1, "false": 0}
# The options with which a solver reads SMT-LIB 2 from its standard input. The text is the same for each of them.
_READS_INPUT = {"z3": ("-in",), "cvc5": ("--lang=smt2", "-")}
SOLVERS = tuple(_READS_INPUT)


class SolverError(Exception):
    """The solver is missing, is another version, or did not answer in SMT-LIB 2."""

    def __init__(self, message: str, help: str | None = None) -> None:
        super().__init__(message)
        self.help = help


@dataclass(frozen=True, slots=True)
class Solver:
    name: str
    path: str
    version: str

    def __str__(self) -> str:
        return f"{self.name} {self.version}"


@dataclass(frozen=True, slots=True)
class Answer:
    """`unsat`, `sat` or `unknown`; `values` has the asked names after `sat`."""

    state: str
    values: dict[str, int] = field(default_factory=dict)
    timed_out: bool = False


def _run(command: list[str], text: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, input=text, capture_output=True, text=True, timeout=SECONDS, check=False)
    except OSError as error:
        raise SolverError(f"cannot run the solver '{command[0]}': {error.strerror}") from error


def find_solver(name: str = "z3") -> Solver:
    """Return the solver that a project chose, as it is on PATH."""
    path = which(name)
    if path is None:
        raise SolverError(
            f"verification needs the solver `{name}`, which is not on PATH",
            f"Install {name}; without `--verify` and strict code, Sigil does not need it",
        )
    try:
        said = _run([path, "--version"], "").stdout
    except subprocess.TimeoutExpired:
        said = ""
    version = re.search(rf"{name} version (\d+(?:\.\d+)*)", said, re.IGNORECASE)
    if version is None:
        raise SolverError(f"the solver '{path}' does not say its version")
    return Solver(name, path, version[1])


def question(lines: list[str], names: list[str], *, whole: bool = False) -> str:
    """The text that asks whether these facts can all hold, and with which values. The limit is not a part of it.

    `whole` tells that the numbers are integers of mathematics, not bits.
    """
    asked = ["(check-sat)", *([f"(get-value ({' '.join(names)}))"] if names else [])]
    return "\n".join((f"(set-logic {'QF_NIA' if whole else 'QF_BV'})", *lines, *asked, ""))


def ask(solver: Solver, text: str, resources: int) -> Answer:
    options = f"(set-option :produce-models true)\n(set-option :rlimit {resources})\n"
    try:
        done = _run([solver.path, *_READS_INPUT[solver.name]], options + text)
    except subprocess.TimeoutExpired:
        return Answer("unknown", timed_out=True)
    state, _, rest = done.stdout.partition("\n")
    if state.strip() not in {"unsat", "sat", "unknown"}:
        said = (done.stdout or done.stderr).strip().splitlines()
        raise SolverError(f"the solver '{solver.path}' did not answer: {said[0] if said else 'no output'}")
    values = {}
    if state == "sat":
        for name, value in _VALUE.findall(rest):
            if value.startswith("#"):
                values[name] = int(f"0{value[1:]}", 0)
            else:
                values[name] = _WORDS[value] if value in _WORDS else int(value.strip("()").replace(" ", ""))
    return Answer(state.strip(), values)


__all__ = [
    "BUILD_RESOURCES",
    "CHECK_RESOURCES",
    "SOLVERS",
    "Answer",
    "Solver",
    "SolverError",
    "ask",
    "find_solver",
    "question",
]
