"""The reason of an error of std keeps its value and its memory wherever a program takes it."""

from pathlib import Path

import pytest

from tests.e2e import std_reason_programs as programs
from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_program, run_with_asan

# Coverage: docs/examples/02-intermediate/22-files.sl and docs/examples/04-expert/21c-async-files.sl
pytestmark = E2E_SKIP


@pytest.mark.parametrize("name", ["VALUES", "EFFECTS", "TASKS"])
def test_a_reason_goes_through(tmp_path: Path, name: str) -> None:
    if name == "TASKS":
        require_libuv()
    run_with_asan(tmp_path, getattr(programs, name), getattr(programs, f"{name}_OUTPUT"))


def test_main_prints_the_name_of_a_reason_with_a_number(tmp_path: Path) -> None:
    result = run_program(tmp_path, programs.FLOW, capture_native_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        programs.FLOW_OUTPUT,
        "io error [Other]: read_text '/proc/self/mem': Input/output error\n",
    )
    run_with_asan(tmp_path, programs.FLOW, programs.FLOW_OUTPUT, exit_code=1)
