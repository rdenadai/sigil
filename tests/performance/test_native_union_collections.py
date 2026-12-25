"""Storing the same collection again in a collection of unions does not read its elements.

Coverage program: docs/examples/02-intermediate/28-json-values.sl.
"""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def test_a_list_that_grows_in_a_map_is_not_compared_with_itself(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text("""extern 'C' fn clock() -> int64

fn main() -> None:
    unsafe:
        let started = clock()
    let fields: map[string, Union[int64, list[Union[int64, string]]]] = {}
    let kept: list[Union[int64, list[Union[int64, string]]]] = [int64(0)]
    let items: list[Union[int64, string]] = []
    for i in range(int64(30000)):
        items.append(i)
        fields.set('a', items)
        kept.set(0, items)
    print(items.len())
    unsafe:
        print(clock() - started)
""")
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=120)
    assert result.returncode == 0, result.stderr
    count, microseconds = map(int, result.stdout.split())
    assert count == 30000
    # Below 0.02 s. Reading the elements at each write takes 900 million comparisons, several seconds.
    assert microseconds < 1_000_000
