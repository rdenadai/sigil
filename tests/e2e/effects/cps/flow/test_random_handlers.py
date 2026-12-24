"""Random clauses that resume any number of times, forward, and change shared variables, checked by an interpreter."""

from itertools import count, islice
from pathlib import Path

import pytest

from tests.e2e.effects.cps.flow.handler_programs import random_program
from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: a clause runs statements of its own and resumes the computation.
PROGRAMS = 12


def test_random_handlers_print_what_the_interpreter_prints(tmp_path: Path) -> None:
    programs = filter(None, map(random_program, count()))
    for index, (source, expected) in enumerate(islice(programs, PROGRAMS)):
        directory = tmp_path / str(index)
        directory.mkdir()
        run_with_asan(directory, source, expected)
