from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

FOLDER = Path(__file__).parent
BORROWED_NAMES = """hello 42 hello 42 hello 42
hello 42 hello 42 hello 42 hello 42
hello 42 hello 42 hello 42
[hello 42] [hello 42] [hello 42]
hello 42 left 1 yes 1 option 3
a 1 b 2 a 1 b 2
hello 42 hello 42 hello 42
hello 42
loop 4
"""


@pytest.mark.parametrize(
    ("program", "expected"),
    [("borrowed_names.sl", BORROWED_NAMES), ("borrowed_module_name.sl", "hello 42\n")],
)
def test_destructured_names_own_their_values(tmp_path: Path, program: str, expected: str) -> None:
    run_asan(tmp_path, (FOLDER / program).read_text(encoding="utf-8"), expected)
