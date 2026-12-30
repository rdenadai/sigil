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


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("return K.total", "E0392"),
        ("K.names.append(2)\n    return 1", "E0390"),
        ("K.bump()\n    return 1", "E0390"),
    ],
)
def test_static_reads_and_writes_share_the_same_storage(tmp_path: Path, body: str, code: str) -> None:
    source = f"""class K:
    static total: int32 = 0
    static names: list[int32] = []
    static fn bump() -> None:
        K.total += 1
pure fn count() -> int32:
    {body}
fn main() -> None:
    print(count())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert code in result.stderr
    assert "static field 'K." in result.stderr


@pytest.mark.parametrize("write", [False, True])
def test_foreign_declarations_do_not_hide_module_writers(tmp_path: Path, write: bool) -> None:
    source = """extern 'C' fn abs(x: int32) -> int32 & {}
let base = 1
pure fn read() -> int32:
    return base
fn main():
    print(read())
"""
    if write:
        source += "    base += 1\n"
    result = run_program(tmp_path, source, capture_native_output=True)
    if write:
        assert result.returncode != 0
        assert "E0392" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
