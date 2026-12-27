"""Check native matrix literals, broadcasting, ownership and text."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_broadcasts_and_preserves_matrix_values(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn matrix(number: int32) -> Matrix[int32]:
    return m![[number, 2], [3, 4]]

fn main():
    let initial = matrix(1)
    let alias = initial
    let changed = initial + m![[10], [20]]
    print(changed)
    print(initial)
    print(alias is initial)
    print(alias == matrix(1))
    print(matrix(1) / 2)
    let flags: Matrix[bool] = m![true, false, true]
    print(flags)
    print(m![])
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "[[11, 12],\n [23, 24]]\n[[1, 2],\n [3, 4]]\ntrue\ntrue\n[[0.5, 1],\n [1.5, 2]]\n[true, false, true]\n[]\n",
        "",
    )
