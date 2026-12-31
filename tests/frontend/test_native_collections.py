"""Check conditional ownership and key hashing in the Sigil code generator."""

from pathlib import Path

import pytest

from src.frontend.process import NativeFrontend
from src.module_graph import STD_MODULE_ROOT
from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_class_membership_dispatches_in_evaluation_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Base:
    pub fn contains(self, value: string) -> bool:
        return false

class Lookup(Base):
    pub override fn contains(self, value: string) -> bool:
        print('contains')
        return value == 'found-7'

fn needle() -> string:
    print('needle')
    return `found-{7}`

fn container() -> Base:
    print('container')
    return Lookup()

fn main():
    print(needle() in container())
    print('missing' not in container())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "needle\ncontainer\ncontains\ntrue\ncontainer\ncontains\ntrue\n",
        "",
    )


def test_native_analyzer_provides_index_error_to_standard_collections(native_frontend: None) -> None:
    frontend = NativeFrontend.configured()
    assert frontend is not None
    prelude = (STD_MODULE_ROOT / "language/core.sl").read_bytes().hex()
    modules = ("std.data.collections.queues", "std.data.collections")
    packet = ["sigil-native-analysis/1", prelude]
    for module in modules:
        source = f"""module {module}
export fn check(index: int64, length: int64):
    if index >= length:
        index_error('collection.get', index, length)
"""
        packet.append(f"{module}\t{source.encode().hex()}")
    reply = frontend.run("semantic-wire", ["-"], "\n".join(packet).encode(), "<stdlib>")
    assert (reply.returncode, reply.stderr) == (0, b"")
    assert b"UNSUPPORTED\t" not in reply.stdout
    assert b"SEMANTIC\t" not in reply.stdout
    assert reply.stdout.count(f"INTRINSIC\t{'index_error'.encode().hex()}\t".encode()) == 2


def test_native_analyzer_specializes_standard_collection_queries(native_frontend: None) -> None:
    frontend = NativeFrontend.configured()
    assert frontend is not None
    prelude = (STD_MODULE_ROOT / "language/core.sl").read_bytes().hex()
    source = """module std.data.collections
class Value:
    marker: int32 = 1
export fn query(item: Value, values: list[Value]) -> bool:
    let unique = list_held_once(values) and item_held_once(values, 0) and object_held_once(item)
    let same = values_equal(item, item) and hash_of(item) == hash_of(item)
    let secret = secret_hash_of(item)
    let copied = clone_of([popcount(7)])
    return unique and same and copied.get(0) == 3 and secret == secret
"""
    packet = f"sigil-native-analysis/1\n{prelude}\nstd.data.collections\t{source.encode().hex()}"
    reply = frontend.run("semantic-wire", ["-"], packet.encode(), "<stdlib>")
    assert (reply.returncode, reply.stderr) == (0, b"")
    assert b"UNSUPPORTED\t" not in reply.stdout
    assert b"SEMANTIC\t" not in reply.stdout


@pytest.mark.parametrize("module", ["std.data.collections", "std.data.collections.cache", "std.network.http.wire"])
def test_native_analyzer_resolves_standard_collection_fallback_get(native_frontend: None, module: str) -> None:
    frontend = NativeFrontend.configured()
    assert frontend is not None
    prelude = (STD_MODULE_ROOT / "language/core.sl").read_bytes().hex()
    standard = f"""module {module}
export class Lookup[K, V]:
    pub fn get(self, key: K) -> Option[V]:
        return None

    fn get_or(self, key: K, fallback: V) -> V:
        return fallback
"""
    client = f"""module client
from {module} import Lookup

fn with_fallback(items: Lookup[int32, string]) -> string:
    return items.get(1, 'fallback')

fn optional_values(items: Lookup[int32, Option[string]]) -> Option[string]:
    return items.get(key=1)

fn ordinary_get(items: Lookup[int32, string]) -> Option[string]:
    return items.get(1)
"""
    packet = f"sigil-native-analysis/1\n{prelude}\n{module}\t{standard.encode().hex()}\nclient\t{client.encode().hex()}"
    reply = frontend.run("semantic-wire", ["-"], packet.encode(), "<stdlib>")
    assert (reply.returncode, reply.stderr) == (0, b"")
    assert b"UNSUPPORTED\t" not in reply.stdout
    assert b"SEMANTIC\t" not in reply.stdout


@pytest.mark.e2e
def test_native_priority_queue_infers_order_and_accepts_default_keys(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.data.collections as collections
from std.data.collections import PriorityQueue

record Job:
    name: string
    due: int32

fn first[T: Comparable](items: list[T]) -> Option[T]:
    return PriorityQueue[T](items).pop()

fn main():
    let jobs = PriorityQueue[Job](by=lambda job => job.due)
    jobs.add(Job { name: 'later', due: 9 })
    jobs.add(Job { name: 'now', due: 1 })
    print((jobs.pop() ?? Job { name: 'empty', due: 0 }).name)
    let numbers = collections.PriorityQueue[int32]([3, 1, 2], descending=true)
    print(numbers.pop() ?? -1)
    print(first(['second', 'first']) ?? 'empty')
    let names = PriorityQueue[string](['b', 'a'], lambda name => name)
    print(names.pop() ?? 'empty')
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "now\n3\nfirst\na\n", "")


@pytest.mark.e2e
def test_native_list_spread_retains_objects_and_preserves_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Label:
    pub text: string
    fn new(text: string):
        self.text = text
fn merge(values: list[Label]) -> list[Label]:
    return [Label('first'), ...values, ...[Label('last')]]
fn main():
    let values = [Label('middle'.upper())]
    let copied = merge(values)
    values.clear()
    for item in copied:
        print(item.text)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "first\nMIDDLE\nlast\n", "")


@pytest.mark.e2e
def test_native_list_spread_consumes_built_in_sources(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main() -> Result[None, PipelineError]:
    let fixed: array[int32, 2] = ![3, 4]
    let frozen: tuple[int32, ...] = (5, 6)
    let numbers = [0, ...range(1, 3), ...fixed, ...frozen, ...iter([7, 8])]
    for number in numbers:
        print(number)
    let text = [...'é𝄞']
    for scalar in text:
        print(scalar)
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\n1\n2\n3\n4\n5\n6\n7\n8\né\n𝄞\n", "")


@pytest.mark.e2e
def test_native_list_spread_propagates_iterator_failures(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main() -> Result[None, Error]:
    let items = ['before']
    let cursor = iter(items)
    items.append('after')
    let _ = ['first'.upper(), ...cursor]
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout) == (1, "")
    assert "source mutated during iteration" in result.stderr


@pytest.mark.e2e
def test_native_codegen_evaluates_membership_left_to_right(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """let current = ''
fn replace() -> list[string]:
    current := `other-{2}`
    return [`kept-{1}`]
fn main():
    current := `kept-{1}`
    print(current in replace())
    let maybe: Option[string] = 'present'
    let missing: Option[string] = None
    let values = [maybe, missing]
    print('present' in values)
    print(None in values)
    print(2 not in {1, 3})
    print('a' in {'a': 1, 'b': 2})
    print('é' in 'café')
    print(7 in 9..=7)
    print(7 not in 9..7)
    print(3 in range(9, 0, -3))
    print(5 not in range(9, 0, -3))
    print(4 not in range(4))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\n" * 11, "")


@pytest.mark.e2e
def test_native_codegen_maps_keep_values_across_lookup_and_iteration(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Snapshot:
    words: map[string, string]
fn word(n: int32) -> string:
    return `word-{n}`
fn main():
    let names = {word(1): word(2), word(3): word(4), word(5): word(6)}
    let snapshot = Snapshot { words: names }
    let alias = names
    print(names is alias)
    print(names == snapshot.words)
    print(names.get(word(1), word(99)))
    print(names.get(word(99), word(7)))
    print(names.contains(word(2), by=MapPart.Value))
    print(names.remove(word(3)) ?? 'missing')
    print(names.remove(word(3)) ?? 'missing')
    names.set(word(1), word(8))
    for label, value in names:
        if label == word(1):
            continue
        print(value)
    for label, _ in names:
        print(label)
    print(names.keys().len())
    print(names.values().get(0))
    names.clear()
    print(len(names))
    print(snapshot.words.get(word(1)) ?? 'missing')
    let optional: map[string, Option[string]] = {word(1): None, word(2): word(3)}
    print(optional.get(word(1)) ?? 'missing')
    print(optional.get(word(2)) ?? 'missing')
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "true\ntrue\nword-2\nword-7\ntrue\nword-4\nmissing\nword-6\nword-1\nword-5\n2\nword-8\n0\n"
        "word-2\nmissing\nword-3\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_hashes_scalar_enum_and_record_keys(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Kind:
    Cold
    Warm
record Temperature:
    state: Kind
    offset: float64
    name: Option[string]
fn label(state: Kind) -> string:
    return match state:
        Cold => 'cold'
        Kind.Warm => 'warm'
fn main():
    let samples: set[float64] = {-0.0, 0.0}
    print(len(samples))
    print(samples.add(42.0))
    print(samples.add(42.0))
    print(samples.remove(0.0))
    print(samples.remove(0.0))
    for index, value in samples:
        print(index)
        print(value == 42.0)
    samples.clear()
    print(samples.len())
    let cold = Temperature { state: Kind.Cold, offset: -0.0, name: None }
    let cold_again = Temperature { state: Kind.Cold, offset: 0.0, name: None }
    let warm = Temperature { state: Kind.Warm, offset: 1.0, name: 'sample' }
    let temperatures = {cold: 'first', warm: label(warm.state)}
    print(temperatures.get(cold_again) ?? 'missing')
    print(temperatures.get(warm) ?? 'missing')
    print(label(cold.state))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "1\ntrue\nfalse\ntrue\nfalse\n0\ntrue\n0\nfirst\nwarm\ncold\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_hashes_class_keys_and_releases_partial_maps(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Key:
    pub id: int32
    pub name: string
    fn new(self, id: int32, name: string):
        self.id = id
        self.name = name
    pub fn equals(self, other: Self) -> bool:
        return self.id == other.id
    pub fn hash(self) -> int64:
        return int64(self.id) % 3
fn item(id: int32) -> Key:
    return Key(id, `entry-{id}`)
fn fail(n: int32) -> Result[string, string]:
    return Err(`failed-{n}`)
fn build() -> Result[map[Key, string], string]:
    return Ok({item(1): 'kept', item(2): try fail(2)})
fn fallback(entries: map[Key, string]) -> Result[string, string]:
    return Ok(entries.get(item(1), try fail(3)))
fn main():
    let key = item(1)
    let entries = {key: 'first', item(4): 'collision'}
    print(entries.get(item(1)) ?? 'missing')
    print(entries.get(item(4)) ?? 'missing')
    print(entries.contains(item(7)))
    print(match build():
        Ok(_) => 'unexpected success'
        Err(message) => message)
    print(match fallback(entries):
        Ok(_) => 'unexpected success'
        Err(message) => message)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "first\ncollision\nfalse\nfailed-2\nfailed-3\n",
        "",
    )


@pytest.mark.e2e
def test_native_union_infers_literal_from_the_only_collection_shape(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Items = Union[list[int64], map[string, int64]]

fn count(values: Items = []) -> int64:
    return match values:
        items: list[int64] => items.len()
        fields: map[string, int64] => fields.len()

fn main():
    print(count())
    print(count([1, 2]))
    print(count({'one': 1}))
    print(count({}))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\n2\n1\n0\n", "")


@pytest.mark.e2e
def test_native_list_search_and_captured_key_sort(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let ordered: list[int64] = [1, 2, 2, 8]
    print(ordered.search(value=2))
    print(ordered.search(3))
    let missing: list[int32] = []
    print(missing.search(1))
    let offset = 6
    let values = [2, 8, 4, 5]
    values.sort(by=lambda value => (abs(value - offset), value))
    print(values)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\nNone\nNone\n[5, 4, 8, 2]\n", "")


@pytest.mark.e2e
def test_native_context_widens_each_numeric_list_element(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn positions(at: int32, high: int64) -> list[int64]:
    return [at, 0, high, at + 1]

fn main() -> None:
    print(positions(-4, 4294967299))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[-4, 0, 4294967299, -3]\n", "")


@pytest.mark.e2e
def test_native_named_collection_operands_preserve_source_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn word(s: string) -> string:
    print(s)
    return `{s}!`

fn at() -> int64:
    print('index')
    return 0

fn main() -> None:
    let items: list[string] = []
    items.append(value='first')
    items.set(value=word('second'), index=at())
    print(items.get(index=0))
    let table: map[string, string] = {}
    table.set(value=word('third'), key=word('key'))
    print(table.get(fallback='missing', key='key!'))
    print(table.get(fallback=word('none'), key='other'))
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    expected = "second\nindex\nsecond!\nthird\nkey\nthird!\nnone\nnone!\n"
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, expected, "")


@pytest.mark.parametrize(
    ("statement", "codes"),
    [
        ("let a = Ok([])", ["E0373"]),
        ("let a = Bag { items: [] }", ["E0373"]),
        ("let a: Union[list[int32], list[string]] = []", ["E0373"]),
        ("print((flag ? None : []) ?? [])", ["E0373", "E0373"]),
        ("let a: list[int32] = ![]", ["E0300"]),
        ("let a: map[string, int32] = []", ["E0300"]),
        ("let a = wide_only(...([],))", ["E0307"]),
        ("let a: Union[list[int8], list[Word]] = [-129]", ["E0300"]),
    ],
)
def test_open_collection_diagnostics_keep_the_consuming_place(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], statement: str, codes: list[str]
) -> None:
    import json

    from src.cli.command import main as check
    from tests.frontend.native_check import run_check

    entry = tmp_path / "main.sl"
    entry.write_text(
        "type Word = string where len(value) > 0\n"
        "record Bag[A]:\n    items: list[A]\n"
        "fn wide_only(a: int64) -> int64:\n    return a\n"
        f"fn run(flag: bool) -> None:\n    {statement}\n"
    )
    assert check(["check", "--format=json", str(entry)]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [issue["code"] for issue in expected] == codes
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected
