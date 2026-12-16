import subprocess
import sys
from pathlib import Path


def test_every_native_test_has_the_e2e_marker() -> None:
    command = [sys.executable, "-m", "pytest", "tests/e2e", "--collect-only", "-q", "-m", "not e2e"]
    result = subprocess.run(
        command, cwd=Path(__file__).parents[1], capture_output=True, text=True, check=False, timeout=120
    )

    assert result.returncode == 5, result.stdout  # pytest exits with 5 when it selects no test
