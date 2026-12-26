"""Check that defaults and spreads preserve record field order and ownership."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_constructs_imported_records_with_defaults_and_spreads(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "settings.sl").write_text(
        """module settings
export record Settings:
    name: string
    label: string = 'default'
    history: list[string] = ['initial']
"""
    )
    (tmp_path / "main.sl").write_text(
        """from settings import Settings
fn written(name: string) -> string:
    print(name)
    return `{name}-value`
fn main():
    let base = Settings { name: written('base') }
    let copy = Settings { label: written('before'), ...base, name: written('after') }
    let combined = Settings { ...copy, ...base, label: written('last') }
    print(copy.name)
    print(copy.label)
    print(combined.name)
    print(combined.label)
    print(combined.history.get(0))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "base\nbefore\nafter\nlast\nafter-value\ndefault\nbase-value\nlast-value\ninitial\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_compares_managed_record_fields(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Entry:
    name: string
    attributes: list[string]
let saved = Entry { name: 'initial', attributes: [] }
fn replace() -> Entry:
    saved := Entry { name: 'next', attributes: ['extra'] }
    return Entry { name: 'initial', attributes: [] }
fn main():
    print(saved == replace())
    print(saved != Entry { name: 'next', attributes: [] })
    print(saved == Entry { name: 'next', attributes: ['extra'] })
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\ntrue\ntrue\n", "")
