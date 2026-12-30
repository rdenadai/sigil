"""Read promises must account for writes in the last importer."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("write", [False, True])
def test_importer_can_write_through_a_returned_list(tmp_path: Path, write: bool) -> None:
    (tmp_path / "library.sl").write_text(
        """export let shared: list[int32] = [1]
export pure fn count() -> int64:
    return shared.len()
export fn give() -> list[int32]:
    return shared
""",
        encoding="utf-8",
    )
    source = """import library
fn main() -> None:
    print(library.count())
"""
    if write:
        source += "    library.give().append(2)\n"
    result = run_program(tmp_path, source, capture_native_output=True)
    if write:
        assert result.returncode != 0
        assert "E0392" in result.stderr
        assert "'count' is declared pure but reads the module variable 'shared', which can change" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
