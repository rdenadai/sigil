"""`x := x.append(v)` reuses the nodes of `x` when nothing else holds them, and no other version can tell.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, compile_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
IMPORT = "from std.data.collections import PersistentMap, PersistentSet, PersistentVector\n\n"

MAIN = "fn main() -> Result[None, PipelineError]:\n    "

# Two keys in three have the same hash, so the entries reach the last level of the tree.
KEY = """
class Key:
    pub n: int32

    fn new(n: int32):
        self.n = n

    pub fn equals(self, other: Key) -> bool:
        return self.n == other.n

    pub fn hash(self) -> int64:
        return self.n % 3 == 0 ? int64(self.n) : int64(7)

"""


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
@pytest.mark.parametrize(
    ("declarations", "kind", "key"),
    [("", "int32", "at"), ("", "string", "`{at}`"), (KEY, "Key", "Key(at)")],
    ids=["numbers", "strings", "objects"],
)
def test_maps_and_sets_match_builtin_ones_and_keep_versions(
    tmp_path: Path, declarations: str, kind: str, key: str, optimize: bool
) -> None:
    source = f"""{IMPORT}{declarations}
fn copied(rows: map[{kind}, string]) -> map[{kind}, string]:
    let copy: map[{kind}, string] = {{}}
    for key in rows.keys():
        copy.set(key, rows.get(key, ''))
    return copy

fn main() -> None:
    let rows = PersistentMap[{kind}, string]({{}})
    let model: map[{kind}, string] = {{}}
    let names = PersistentSet[{kind}]({{}})
    let name_model: set[{kind}] = {{}}
    let old_rows: list[PersistentMap[{kind}, string]] = []
    let old_models: list[map[{kind}, string]] = []
    let old_names: list[PersistentSet[{kind}]] = []
    let old_sizes: list[int64] = []
    let seed: int64 = 12345
    for step in range(3000):
        seed := (seed * 1103515245 + 12345) % 2147483648
        let choice = seed // 65536 % 10
        let at = int32(seed // 7 % 90)
        if choice < 3 or choice < 7 and step % 1000 < 500:
            rows := rows.set({key}, `{{step}}`)
            model.set({key}, `{{step}}`)
            names := names.add({key})
            name_model.add({key})
        else:
            rows := rows.remove({key})
            model.remove({key})
            names := names.remove({key})
            name_model.remove({key})
        assert rows.len() == model.len() and names.len() == name_model.len()
        assert rows.get({key}, '-') == model.get({key}, '-')
        if step % 50 < 2:
            old_rows.append(rows)
            old_models.append(copied(model))
            old_names.append(names)
            old_sizes.append(names.len())
    for i in range(old_rows.len()):
        assert old_rows.get(i).to_map() == old_models.get(i)
        assert old_rows.get(i).equals(PersistentMap[{kind}, string](old_models.get(i)))
        assert old_names.get(i).len() == old_sizes.get(i) and old_names.get(i).to_set().len() == old_sizes.get(i)
        for key in old_models.get(i).keys():
            assert key in old_names.get(i)
    print(old_rows.len())
"""
    run_with_asan(tmp_path, source, "120\n", optimize=optimize)


VECTOR = "PersistentVector[int64]"
CASES = {
    "another-name": (
        "",
        """let x = PersistentVector[int64]([1, 2])
    let y = x
    x := x.append(3)
    x := x.set(0, 9)
    x := x.pop()
    print(`{x.to_list()} {y.to_list()}`)""",
        "[9, 2] [1, 2]",
    ),
    "a-parameter": (
        f"""fn longer(x: {VECTOR}) -> {VECTOR}:
    x := x.append(3)
    x := x.set(0, 9)
    return x
""",
        """let x = PersistentVector[int64]([1, 2])
    let y = longer(x)
    print(`{x.to_list()} {y.to_list()} {longer(PersistentVector([5])).to_list()}`)""",
        "[1, 2] [9, 2, 3] [9, 3]",
    ),
    "a-pure-function": (
        f"""pure fn count(n: int64) -> {VECTOR}:
    let x = PersistentVector[int64]([])
    for i in range(n):
        x := x.append(i)
    return x

const FIRST: {VECTOR} = PersistentVector[int64]([1])

pure fn after(x: {VECTOR} = FIRST) -> {VECTOR}:
    x := x.append(2)
    return x
""",
        """print(count(3).to_list())
    print(`{after().to_list()} {after().to_list()} {FIRST.to_list()}`)""",
        "[0, 1, 2]\n[1, 2] [1, 2] [1]",
    ),
    "a-closure": (
        "",
        """let x = PersistentVector[int64]([1])
    let read = lambda => x.to_list()
    x := x.append(2)
    print(`{x.to_list()} {read()}`)""",
        "[1, 2] [1]",
    ),
    "a-record-and-a-tuple": (
        f"""record State:
    values: {VECTOR}
""",
        """let x = PersistentVector[int64]([1])
    let state = State { values: x }
    let pair = (x, 1)
    x := x.append(2)
    let held = state.values
    held := held.set(0, 7)
    print(`{x.to_list()} {state.values.to_list()} {held.to_list()}`)
    let (first, _) = pair
    print(first.to_list())""",
        "[1, 2] [1] [7]\n[1]",
    ),
    "a-frozen-copy": (
        """record State:
    values: PersistentVector[list[int64]]

fn taken() -> PersistentVector[list[int64]]:
    let state = State { values: PersistentVector[list[int64]]([[1], [2]]) }
    return state.values
""",
        """let x = taken()
    let y = x
    x := x.append([3])
    x := x.set(0, [4])
    x := x.append([5])
    print(`{x.to_list()} {y.to_list()}`)""",
        "[[4], [2], [3], [5]] [[1], [2]]",
    ),
    "a-loop-over-it": (
        "",
        """let x = PersistentVector[int64]([1, 2])
    for i in x:
        x := x.append(i * 10)
        x := x.set(1, 7)
    print(x.to_list())""",
        "[1, 7, 10, 20]",
    ),
    "an-argument-that-replaces-it": (
        "",
        """let x = PersistentVector[int64]([1, 2])
    let saved = x
    x := x.append((x := PersistentVector[int64]([5])).len())
    print(`{x.to_list()} {saved.to_list()}`)
    x := x.append((saved := x.append(6)).len())
    print(`{x.to_list()} {saved.to_list()}`)""",
        "[1, 2, 1] [1, 2]\n[1, 2, 1, 4] [1, 2, 1, 6]",
    ),
    "a-field": (
        f"""class Log:
    pub items: {VECTOR} = PersistentVector[int64]([])
    pub saved: {VECTOR} = PersistentVector[int64]([])

    pub fn save(self) -> int64:
        self.saved := self.items
        return 1

    pub fn restart(self) -> int64:
        self.save()
        self.items := PersistentVector[int64]([8])
        return 2

    pub fn run(self) -> None:
        self.items := self.items.append(0)
        self.items := self.items.append(self.save())
        self.items := self.items.append(self.restart())
""",
        """let log = Log()
    log.run()
    log.items := log.items.append(4)
    print(`{log.items.to_list()} {log.saved.to_list()}`)""",
        "[0, 1, 2, 4] [0, 1]",
    ),
    "a-key-that-reads-a-module-variable": (
        """class Key:
    pub n: int32

    fn new(n: int32):
        self.n = n

    pub fn equals(self, other: Key) -> bool:
        keep()
        return self.n == other.n

    pub fn hash(self) -> int64:
        keep()
        return 1

let seen = PersistentSet[Key]({})
let saved = PersistentSet[Key]({})

fn keep() -> None:
    saved := seen
""",
        """seen := seen.add(Key(1))
    print(`{seen.len()} {saved.len()}`)
    seen := seen.add(Key(2))
    print(`{seen.len()} {saved.len()}`)""",
        "1 0\n2 1",
    ),
    "a-class-that-extends-it": (
        """class Loud(PersistentVector[int64]):
    pub override fn append(self, value: int64) -> PersistentVector[int64]:
        print('loud')
        return super.append(value)
""",
        """let x: PersistentVector[int64] = Loud([1])
    x := x.append(2)
    x := x.append(3)
    print(x.to_list())""",
        "loud\n[1, 2, 3]",
    ),
    "a-collection-of-collections": (
        "",
        """let x = PersistentVector[PersistentVector[int64]]([PersistentVector([1])])
    let inner = x.get(0)
    inner := inner.append(2)
    x := x.append(inner)
    inner := inner.append(3)
    x := x.set(0, inner)
    inner := inner.set(0, 9)
    for each in x:
        print(each.to_list())""",
        "[1, 2, 3]\n[1, 2]",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_no_other_holder_sees_an_update(tmp_path: Path, name: str) -> None:
    declarations, body, expected = CASES[name]
    run_with_asan(tmp_path, f"{IMPORT}{declarations}\n{MAIN}{body}\n    return Ok(None)\n", f"{expected}\n")


def test_an_effect_that_resumes_twice_gives_each_run_its_own_version(tmp_path: Path) -> None:
    source = f"""{IMPORT}effect Choose:
    fn next() -> int64:
        ...

fn path() -> list[int64] & {{Choose}}:
    let x = PersistentVector[int64]([0])
    x := x.append(perform Choose.next())
    x := x.append(perform Choose.next())
    x := x.set(0, 9)
    return x.to_list()

fn main() -> None:
    let paths: list[int64] = handle path():
        effect Choose.next():
            let first = resume 1
            let second = resume 2
            return [...first, ...second]
    print(paths)
"""
    run_with_asan(tmp_path, source, "[9, 1, 1, 9, 1, 2, 9, 2, 1, 9, 2, 2]\n")


def test_a_worker_has_collections_of_its_own(tmp_path: Path) -> None:
    source = f"""{IMPORT}import std.concurrent.worker as worker
from std.concurrent.worker import WorkerError

fn longer(items: list[int64]) -> list[int64]:
    let x = PersistentVector[int64](items)
    let y = x
    for i in range(int64(40)):
        x := x.append(i)
        x := x.set(0, i)
    return [x.len(), y.len(), x.get(0), y.get(0)]

async fn main() -> Result[None, WorkerError]:
    let items: list[int64] = [1, 2]
    let first = try worker.spawn(longer, items)
    let second = try worker.spawn(longer, items)
    print(`{{try await worker.join(first)}} {{try await worker.join(second)}}`)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "[42, 2, 39, 1] [42, 2, 39, 1]\n")


@pytest.mark.skipif(sys.platform != "linux", reason="the GNU linker counts the allocations")
def test_reads_and_updates_in_place_allocate_nothing(tmp_path: Path) -> None:
    source = tmp_path / "program.sl"
    source.write_text("""from std.data.collections import Deque, PersistentVector

extern 'C' fn allocation_calls() -> int64

fn main() -> None:
    let items: list[int64] = [...range(int64(2000))]
    let vector = PersistentVector[int64](items)
    let queue = Deque[int64](items)
    let sum: int64 = 0
    unsafe:
        let before = allocation_calls()
    for i in range(int64(2000)):
        vector := vector.set(i, i + 1)
        queue.set(i, i + 1)
        sum += vector.get(i) + queue.get(i)
    unsafe:
        print(allocation_calls() - before)
    print(sum)
""")
    wrapped = ",".join(f"--wrap={name}" for name in ("malloc", "calloc", "realloc", "free"))
    counter = ROOT / "tests/benchmarks/persistent_versions/allocations.c"
    built = compile_program(source, tmp_path, f"--link-arg={counter}", f"--link-arg=-Wl,{wrapped}")
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(tmp_path / "program")], capture_output=True, text=True, check=False, timeout=60)
    # The loop uses the bounds directly, so even the range needs no allocation.
    assert result.stdout == "0\n4002000\n", result.stderr
