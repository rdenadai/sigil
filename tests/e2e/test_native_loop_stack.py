"""Native coverage for docs/examples/01-basics/06-control-flow.sl."""

from __future__ import annotations

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    "body",
    [
        "let step: int64 = 1\n        total += step",
        "let pair: tuple[int64, int64] = (1, 2)\n        let (step, _) = pair\n        total += step",
        "for letter in 'a':\n            total += one",
        "for inner in 0..1:\n            total += one",
        "for item in numbers:\n            total += item",
        "total += match flag:\n            true => one\n            _ => zero",
        "let add: Callable[int64, int64] = lambda value: int64 -> int64 => value + one\n        total += add(0)",
    ],
    ids=["let", "tuple", "string", "range", "array", "match", "lambda"],
)
def test_long_loop_reuses_its_stack(tmp_path, body):
    source = f"""fn main() -> None:
    let total: int64 = 0
    let zero: int64 = 0
    let one: int64 = 1
    let flag: bool = true
    let numbers: array[int64, 1] = ![1]
    for index in 0..1500000:
        {body}
    print(total)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1500000\n"


def test_each_iteration_keeps_its_own_captured_value(tmp_path):
    source = """fn main() -> None:
    let adders: list[Callable[int32, int32]] = []
    for index in 0..3:
        let offset: int32 = index * 10
        adders.append(lambda value: int32 -> int32 => value + offset)
    for add in adders:
        print(add(1))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n11\n21\n"
