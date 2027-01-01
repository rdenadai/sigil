"""An inner purity promise still holds when its enclosing function is impure."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("promise", ["pure fn put() -> None:", "fn put() -> None & {}:"])
def test_local_promise_rejects_mutating_an_outer_collection(tmp_path: Path, promise: str) -> None:
    source = f"""fn main() -> None:
    let values = [1]
    {promise}
        values.append(2)
    put()
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "'put' is declared pure but changes a value of the function around it" in result.stderr


def test_local_promise_can_read_a_captured_collection(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let values = [3]
    pure fn get() -> int32:
        return values.get(0)
    print(get())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_a_lambda_can_call_a_pure_local_function(tmp_path: Path) -> None:
    source = """pure fn example() -> int32:
    pure fn inner(value: int32) -> int32:
        return value * 2
    let operation = lambda value: int32 -> int32 & {} => inner(value)
    return operation(3)
fn main() -> None:
    print(example())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n"
