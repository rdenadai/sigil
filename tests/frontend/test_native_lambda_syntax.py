from __future__ import annotations

import subprocess
from pathlib import Path


def test_native_rejects_lambda_parameters_in_parentheses(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text("fn main() -> None:\n    let f = lambda (x: int32) => x + 1\n    print(f(1))\n")

    result = subprocess.run(
        [native_codegen, "check", "main.sl"], cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60
    )

    assert result.returncode != 0
    assert "Expected a name" in result.stdout + result.stderr
