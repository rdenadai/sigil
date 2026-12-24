"""Random programs around docs/examples/04-expert/29-pure-functions.sl: no pure function has an effect that shows."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors
from tests.e2e.native_harness import E2E_SKIP, run_program
from tests.e2e.pure_programs.heap import HeapGenerator
from tests.e2e.pure_programs.members import MemberGenerator
from tests.e2e.pure_programs.text import TextGenerator
from tests.e2e.pure_programs.calls import Generator, settle, violation

pytestmark = [pytest.mark.e2e, E2E_SKIP]


# Each program had a function with an effect that an earlier version of the analyzer accepted.
@pytest.mark.parametrize(
    ("generator", "seed"),
    [
        *((Generator, seed) for seed in (13, 24, 38)),
        *((HeapGenerator, seed) for seed in (0, 12, 35, 64)),
        *((TextGenerator, seed) for seed in (13, 29, 33)),
        *((MemberGenerator, seed) for seed in (0, 5, 16, 44)),
    ],
)
def test_a_function_that_stays_pure_leaves_no_trace(generator: type, seed: int, tmp_path: Path) -> None:
    program = generator(seed).generate()
    pure = settle(program, lambda source: errors(tmp_path, source))
    result = run_program(tmp_path, program.text(), capture_native_output=True)

    assert result.returncode == 0, result.stderr
    assert pure
    assert violation(result.stdout, pure) is None


@pytest.mark.parametrize(
    ("output", "message"),
    [
        ("#call f\n1\n", "f prints '1\\n'"),
        ("#before f\n1\n#call f\n#after f\n2\n", "f changes '1\\n' to '2\\n'"),
        ("#result f\n1\n#churn f\n5\n#result f\n2\n", "f gives '1\\n' and then '2\\n'"),
        ("#before f\n1\n#call f\n#after f\n1\n#result f\n3\n#result f\n3\n", None),
    ],
)
def test_the_oracle_sees_each_kind_of_effect(output: str, message: str | None) -> None:
    assert violation(output, {"f"}) == message
