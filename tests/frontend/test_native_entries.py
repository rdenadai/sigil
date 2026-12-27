"""Check key/value layout and managed entry fields from map iterators."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_preserves_map_entry_fields(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn source() -> Iterator[Entry[byte, string]]:
    return iter({byte(7): 'seven', byte(8): 'eight'})

fn pair(entry: Entry[byte, string]) -> tuple[byte, string]:
    return entry

fn main() -> Result[None, PipelineError]:
    let entries = try to_list(source())
    for item in entries:
        let (key, value) = pair(item)
        print(key)
        print(value)
        print(item.key == key)
        print(item.value == value)
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\nseven\ntrue\ntrue\n8\neight\ntrue\ntrue\n", "")
