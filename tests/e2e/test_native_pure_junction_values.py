"""A junction holds each receiver and dispatches operations on all of them."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("statement", "code", "detail"),
    [
        ("let j = any(a, b)\n    j.n := 5", "E0391", "changes its parameter 'a'"),
        ("if any(a, b) < b:\n        return", "E0390", "calls 'Item.compare', which prints"),
        ("if any(a, b) == b:\n        return", "E0390", "calls 'Item.equals', which prints"),
    ],
)
def test_a_pure_function_must_check_every_junction_receiver(
    tmp_path: Path, statement: str, code: str, detail: str
) -> None:
    source = f"""class Item:
    pub n: int32 = 1
    pub fn compare(self, other: Self) -> int32:
        print(1)
        return self.n - other.n
    pub fn equals(self, other: Self) -> bool:
        print(1)
        return self.n == other.n
pure fn work(a: Item, b: Item) -> None:
    {statement}
fn main() -> None:
    work(Item(), Item())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert code in result.stderr
    assert detail in result.stderr
