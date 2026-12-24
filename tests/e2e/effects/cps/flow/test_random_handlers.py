"""Random programs with effects, checked by an interpreter or by the same body with ordinary functions."""

from itertools import count, islice
from pathlib import Path

import pytest

from tests.e2e.effects.cps.flow.differential_programs import differential_programs
from tests.e2e.effects.cps.flow.handler_programs import random_program
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: a clause runs statements of its own and resumes the computation.
PROGRAMS = 12


def test_random_handlers_print_what_the_interpreter_prints(tmp_path: Path) -> None:
    programs = filter(None, map(random_program, count()))
    for index, (source, expected) in enumerate(islice(programs, PROGRAMS)):
        directory = tmp_path / str(index)
        directory.mkdir()
        run_with_asan(directory, source, expected)


def test_operations_print_what_ordinary_functions_print(tmp_path: Path) -> None:
    for seed in range(PROGRAMS):
        ordinary, performing = differential_programs(seed)
        directory = tmp_path / f"differential{seed}"
        directory.mkdir()
        printed = run_program(directory, ordinary, capture_native_output=True)
        assert printed.returncode == 0, printed.stderr
        run_with_asan(directory, performing, printed.stdout)
