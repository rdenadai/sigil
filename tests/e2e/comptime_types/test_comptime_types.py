from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

FOLDER = Path(__file__).parent


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        ("lengths.sl", "[1, 2, 3, 4]\n[7]\n[8, 1]\n[1, 8] [10]\n"),
        ("inferred_none.sl", "4\ntext 1\n"),
    ],
)
def test_build_accepts_what_check_accepts(tmp_path: Path, program: str, expected: str) -> None:
    run_asan(tmp_path, (FOLDER / program).read_text(encoding="utf-8"), expected)
