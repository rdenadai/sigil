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
    assert issues[0]["message"] == "'Key' cannot derive Comparable: the field 'items' does not have it"
    assert issues[0]["note"] == "Values of type list[int32] have no order"
    assert (issues[0]["line"], issues[0]["column"], issues[0]["endColumn"]) == (3, 5, 10)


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


@pytest.mark.e2e
def test_native_refines_assignment_target_only_inside_the_matching_arm(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Value[T]:
    Number { n: int64 } -> Value[int64]
    Other

fn select[T](input_value: Value[T], fallback: T) -> T:
    let total = fallback
    match input_value:
        Number { n } => total := n
        Other => total := fallback
    return total

fn main():
    print(select(Value.Number { n: 8 }, int64(1)))
    print(select(Value[string].Other, 'fallback'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "8\nfallback\n", "")


@pytest.mark.e2e
def test_native_uses_later_fields_to_infer_a_fieldless_enum_variant(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

fn main():
    let tree = Tree.Node { left: Tree.Leaf, value: 'x', right: Tree.Leaf }
    print(tree)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "Node { left: Leaf, value: x, right: Leaf }\n", "")


@pytest.mark.e2e
def test_native_refines_member_and_callable_types_in_variant_arms(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Expr[T]:
    Number { value: int64 } -> Expr[int64]
    Text { value: string } -> Expr[string]
class Cell[T]:
    pub held: T
    fn new(held: T):
        self.held = held
fn show[T](expr: Expr[T], cell: Cell[T], render: Callable[T, string]) -> string:
    return match expr:
        Number { value } => render(value + cell.held)
        Text { value } => render(`{value}{cell.held}`)
fn main() -> None:
    print(show(Expr.Number { value: 3 }, Cell[int64](4), lambda n => `{n}`))
    print(show(Expr.Text { value: 'a' }, Cell[string]('b'), lambda s => s))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\nab\n", "")


@pytest.mark.e2e
def test_specialized_aggregate_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """@derive(Default)
record Pair[A, B]:
    a: A
    b: B

fn make[T: Default]() -> T:
    return T.default()

fn main() -> None:
    let pair = Pair[int32, string].default()
    let other = make[Pair[int32, string]]()
    let (count, names) = tuple[int32, list[string]].default()
    print(pair.a)
    print(other.b.len())
    print(count)
    print(names.len())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n0\n0\n0\n"


@pytest.mark.e2e
def test_class_list_pattern_keeps_the_selected_object_alive(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Item:
    pub n: int32 = 42

fn selected(item: Item) -> int32:
    return match [item]:
        [value] => value.n
        _ => 0

fn main() -> None:
    print(selected(Item()))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@pytest.mark.e2e
def test_complex_default_is_zero(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn zero[T: Default]() -> T:
    return T.default()

fn main() -> None:
    let value: complex = complex.default()
    print(value == complex(0, 0))
    print(zero[complex]() == value)
    print(1i.negate())
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\ntrue\n0-1i\n", "")


def test_union_payload_checked_after_record_specialization(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    for argument, expected in [("string", []), ("Result[int32, int32]", [("E0381", 4, 16)])]:
        source.write_text(
            f"""record Box[T]:
    value: Result[union[int32, T], int32]

fn take(value: Box[{argument}]) -> None:
    return
""",
            encoding="utf-8",
        )
        result = subprocess.run(
            [native_codegen, "check", "--format=json", source], check=True, text=True, capture_output=True, timeout=20
        )
        issues = json.loads(result.stdout)["diagnostics"]
        assert [(item["code"], item["line"], item["column"]) for item in issues] == expected


def test_main_parameter_participates_in_recursive_field_check(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Node:
    next: Node

fn main(node: Node) -> None:
    let values: tuple[Node, ...] = (node,)
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [native_codegen, "check", "--format=json", source], check=True, text=True, capture_output=True, timeout=20
    )
    issues = json.loads(result.stdout)["diagnostics"]
    assert [(item["code"], item["line"], item["column"]) for item in issues] == [("E0379", 5, 9)]
