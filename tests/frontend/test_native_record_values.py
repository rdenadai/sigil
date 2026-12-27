"""Check that defaults and spreads preserve record field order and ownership."""

import json
from pathlib import Path
import subprocess

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_derived_record_arithmetic_checks_refined_fields(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Percent = int32 where value >= 0 and value <= 100

@derive(Addable)
record Progress:
    done: Percent

fn main():
    let start = Progress { done: 40 }
    let next = Progress { done: 30 }
    print((start + next).done)
    let _ = start + Progress { done: 70 }
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert result.returncode != 0
    assert result.stdout == "70\n"
    assert "contract violated: Percent requires" in result.stderr


@pytest.mark.e2e
def test_native_orders_derived_records_and_enum_payloads(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """@derive(Comparable)
record Key:
    group: string
    serial: int32

@derive(Comparable)
enum Label:
    Empty
    Named { name: string }
    Limit

fn main():
    let keys = [Key { group: 'b', serial: 0 }, Key { group: 'a', serial: 3 }, Key { group: 'a', serial: 1 }]
    keys.sort()
    print(keys.get(0).serial)
    print(keys.get(1).serial)
    let labels = [Label.Limit, Label.Named { name: 'y' }, Label.Empty, Label.Named { name: 'x' }]
    labels.sort()
    print(labels)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "1\n3\n[Empty, Named { name: x }, Named { name: y }, Limit]\n",
        "",
    )


def test_native_rejects_comparable_derive_for_an_unordered_field(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """@derive(Comparable)
record Key:
    items: list[int32]

fn main():
    print(0)
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        check=True,
        text=True,
        capture_output=True,
        timeout=20,
    )
    issues = json.loads(result.stdout)["diagnostics"]
    assert len(issues) == 1
    assert issues[0]["code"] == "E0410"
    assert issues[0]["note"].startswith("Field 'Key.items'")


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


@pytest.mark.e2e
def test_native_records_store_persistent_collections_without_changing_old_versions(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.data.collections import PersistentMap, PersistentVector

record Shop:
    stock: PersistentMap[string, int32]
    orders: PersistentVector[string] = PersistentVector[string]([])

record Snapshot:
    groups: PersistentVector[list[int32]]

fn main():
    let original = Shop { stock: PersistentMap[string, int32]({'tea': 3}) }
    let updated = Shop { stock: original.stock.set('tea', 2), orders: original.orders.append('tea') }
    print(original.stock.get('tea', 0))
    print(updated.stock.get('tea', 0))
    print(original.orders.len())
    print(updated.orders.get(0))
    let items = [2]
    let current = PersistentVector[list[int32]]([items])
    let saved = Snapshot { groups: current }
    items.append(3)
    print(current.get(0).len())
    print(saved.groups.get(0).len())
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "3\n2\n0\ntea\n2\n1\n", "")
