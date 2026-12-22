"""User declarations must not take the linker name of a C library or runtime symbol."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("name", "source", "expected"),
    [
        (
            "pow",
            "fn pow(a: float64, b: float64) -> float64:\n    return 42.0\n\n"
            "fn main() -> None:\n    let x: float64 = 2.0\n    print(x ** 0.5)\n",
            "1.4142135623730951\n",
        ),
        (
            "floor",
            "fn floor(a: float64) -> float64:\n    return 42.0\n\n"
            "fn main() -> None:\n    let x: float64 = 7.0\n    print(x // 2.0)\n",
            "3\n",
        ),
        (
            "printf",
            "fn printf(x: int32) -> int32:\n    return x + 1\n\nfn main() -> None:\n    print(printf(1))\n",
            "2\n",
        ),
        (
            "malloc",
            "fn malloc(x: int64) -> int64:\n    return 0\n\nfn main() -> None:\n    print([1, 2, 3])\n",
            "[1, 2, 3]\n",
        ),
        (
            "stdout",
            "let stdout: int64 = 7\n\nfn main() -> None:\n    print('hello')\n    print(stdout)\n",
            "hello\n7\n",
        ),
    ],
    ids=["pow", "floor", "printf", "malloc", "stdout"],
)
def test_user_declaration_named_like_c_symbol_keeps_c_symbol(
    tmp_path: Path, name: str, source: str, expected: str
) -> None:
    result = run_program(tmp_path, source, capture_native_output=True)

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    assert not re.search(rf'^(define [^\n]*@"?{name}"?\(|@"?{name}"? = )', ir_text, re.MULTILINE)
