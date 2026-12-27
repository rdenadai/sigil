"""Exercise imported calls in the standalone compile-time evaluator."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_keeps_the_lexical_module_of_a_callee(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "factor.sl").write_text(
        """export const FACTOR: int32 = 3

export pure fn next(value: int32) -> int32:
    return value + 1
""",
        encoding="utf-8",
    )
    (tmp_path / "formula.sl").write_text(
        """import factor as base
from factor import FACTOR as STEP
from factor import next as bump

const OFFSET: int32 = 10

pure fn adjust(value: int32) -> int32:
    return bump(value) + OFFSET

export pure fn score(value: int32) -> int32:
    return adjust(value) * STEP + base.FACTOR
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import formula as calc
from formula import score as imported_score

const OFFSET: int32 = 100

pure fn adjust(value: int32) -> int32:
    return value + OFFSET

const QUALIFIED = comptime calc.score(adjust(1))
const DIRECT = comptime imported_score(2)

fn main() -> None:
    print(QUALIFIED)
    print(DIRECT)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "339\n42\n", "")
