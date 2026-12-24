"""The solver: z3, a program of its own that reads SMT-LIB 2 from its standard input."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from shutil import which

# What z3 counts instead of time, so that a slow machine proves the same facts as a fast one.
RESOURCES = 3_000_000
# Only a safety net: no obligation should get here before it has used its resources.
SECONDS = 60
_VALUE = re.compile(r"\((\w+) (#x[0-9a-f]+|#b[01]+|true|false)\)")


class SolverError(Exception):
    """The solver is missing, or did not answer in SMT-LIB 2."""


@dataclass(frozen=True, slots=True)
class Answer:
    """`unsat`, `sat` or `unknown`; `values` has the asked names after `sat`."""

    state: str
    values: dict[str, int] = field(default_factory=dict)
    timed_out: bool = False


def find_solver() -> str:
    solver = which("z3")
    if solver is None:
        raise SolverError("verification needs the solver `z3`, which is not on PATH")
    return solver


def ask(solver: str, lines: list[str], names: list[str]) -> Answer:
    """Tell whether the facts of a script can all hold, and with which values."""
    options = ["(set-option :produce-models true)", f"(set-option :rlimit {RESOURCES})", "(set-logic QF_BV)"]
    questions = ["(check-sat)", *([f"(get-value ({' '.join(names)}))"] if names else [])]
    text = "\n".join((*options, *lines, *questions, ""))
    try:
        done = subprocess.run([solver, "-in"], input=text, capture_output=True, text=True, timeout=SECONDS, check=False)
    except subprocess.TimeoutExpired:
        return Answer("unknown", timed_out=True)
    except OSError as error:
        raise SolverError(f"cannot run the solver '{solver}': {error.strerror}") from error
    state, _, rest = done.stdout.partition("\n")
    if state.strip() not in {"unsat", "sat", "unknown"}:
        said = (done.stdout or done.stderr).strip().splitlines()
        raise SolverError(f"the solver '{solver}' did not answer: {said[0] if said else 'no output'}")
    values = {}
    if state == "sat":
        for name, value in _VALUE.findall(rest):
            values[name] = int(value == "true") if value in {"true", "false"} else int(f"0{value[1:]}", 0)
    return Answer(state.strip(), values)


__all__ = ["Answer", "SolverError", "ask", "find_solver"]
