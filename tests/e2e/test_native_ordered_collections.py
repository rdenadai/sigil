"""The mutable collections of `std.data.collections` with objects, changes during a loop, and many items.

Coverage program: docs/examples/02-intermediate/38-more-collections.sl. The property tests in
tests/properties/ordered_collections_test.sl compare each of them with a simple list or map.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
IMPORT = "from std.data.collections import Deque, LruCache, PriorityQueue, SortedMap, SortedSet\n\n"

OBJECTS = """\
@derive(Cloneable)
class Job:
    pub name: string
    pub due: float64

    fn new(name: string, due: float64):
        self.name = `{name}`
        self.due = due

    pub fn to_string(self) -> string:
        return self.name

    pub fn compare(self, other: Job) -> int32:
        return self.due.compare(other.due)

@derive(Cloneable)
class Line(Deque[Job]):
    fn new(items: list[Job], limit: int64):
        super(items, limit)

fn main() -> None:
    let ana = Job('ana', 3.0)
    let bia = Job('bia', 1.0)
    let caio = Job('caio', 2.0)
    let line = Deque[Job]([ana, bia])
    line.append_first(caio)
    print(`{line.get(0) is caio} {line.first() is None} {line.to_list()}`)
    line.set(2, ana)
    line.set(0, line.get(1))
    print(line.to_list())
    let copy = line.clone()
    print(`{copy.get(0) is line.get(0)} {copy.len()}`)
    line.clear()
    print(`{line.pop()} {line.pop_first()} {line.len()} {copy.to_list()}`)
    let own = Line([ana], 1)
    own.append(bia)
    print(own.to_list())
    let missing: Option[Job] = None
    let jobs = PriorityQueue[Job]([ana, bia, caio])
    print(`{jobs.first()} {jobs.pop()} {jobs.pop()} {jobs.pop()} {jobs.pop()}`)
    let late = PriorityQueue[Job]([ana, bia, caio], by=lambda job => job.name, descending=true)
    print(`{late.pop()} {late.len()} {late.to_list().len()}`)
    late.clear()
    print(late.pop())
    let huge: float64 = 1e308 * 10.0
    let nan = huge - huge
    let numbers = PriorityQueue[float64]([2.0, nan, 1.0, nan, 0.5])
    print(`{numbers.pop()} {numbers.pop()} {numbers.pop()} {numbers.pop()} {numbers.pop()}`)
    let held = SortedMap[Job, list[string]]({ana: [`x{1}`]})
    held.set(bia, ['b'])
    held.set(Job('other', 3.0), ['c'])
    print(held.to_list())
    let values = held.get(ana, [])
    values.append('more')
    print(held.get(ana))
    print(held.first()?.value)
    print(held.remove(ana))
    print(held.pop())
    print(held.pop_first())
    let floats = SortedSet[float64]({2.0, nan, 1.0})
    floats.add(nan)
    print(`{floats.to_list()} {nan in floats} {floats.between(1.0, 2.5)} {floats.last()}`)
    let cache = LruCache[string, Job](limit=2)
    cache.set('ana', ana)
    cache.set('bia', bia)
    print(`{cache.get('ana', bia) is ana} {cache.get('x', bia) is bia}`)
    cache.set('caio', caio)
    print(cache.to_map())
    let second = cache.clone()
    cache.set('ana', bia)
    print(`{second.to_map()} {cache.to_map()} {cache == second}`)
    let maybe = SortedMap[string, Option[int32]]({'a': None})
    print(`{maybe.get('a')} {maybe.get('a', 1)} {maybe.get('b', 1)} {'a' in maybe}`)
    print(Deque(['a', 'b']) == Deque(['a', 'b']))
    print(PriorityQueue[int32]([2, 1]) == PriorityQueue[int32]([1, 2]))
"""
SHOWN = """\
true false [caio, ana, bia]
[ana, ana, ana]
false 3
None None 0 [ana, ana, ana]
[bia]
bia bia caio ana None
caio 2 2
None
0.5 1 2 nan nan
[(bia, [b]), (ana, [c])]
[c, more]
[b]
[c, more]
(bia, [b])
None
[1, 2, nan] true [1, 2] nan
true true
{ana: ana, caio: caio}
{ana: ana, caio: caio} {caio: caio, ana: bia} false
None None 1 true
true
true
"""


def test_objects_keep_their_owner_in_every_collection(tmp_path: Path) -> None:
    run_with_asan(tmp_path, IMPORT + OBJECTS, SHOWN)


def test_heapify_keeps_rank_order_and_fifo_ties(tmp_path: Path) -> None:
    source = """class Tracker:
    pub seen: list[string] = []

    pub fn rank(self, text: string) -> int64:
        self.seen.append(text)
        return text.len()

fn main() -> None:
    let tracker = Tracker()
    let values = ['a', 'bb', 'ccc', 'dd', 'e', 'fff']
    let queue = PriorityQueue[string](values, by=lambda text => tracker.rank(text), descending=true)
    print(values)
    values.clear()
    print(queue.pop())
    queue.add('gg')
    loop queue.len() > 0:
        print(queue.pop())
    print(tracker.seen)
"""
    expected = """[a, bb, ccc, dd, e, fff]
ccc
fff
bb
dd
gg
a
e
[a, bb, ccc, dd, e, fff, gg]
"""
    run_with_asan(tmp_path, IMPORT + source, expected, optimize=True)


CUSTOM_ORDER = """class Key:
    pub value: int32

    fn new(value: int32):
        self.value = value

    pub fn compare(self, other: Key) -> int32:
        print(`compare {self.value} {other.value}`)
        return self.value.compare(other.value)

fn score(value: int32) -> Key:
    print(`key {value}`)
    return Key(value)

fn main() -> None:
    let queue = PriorityQueue[int32]([4, 3, 2, 1], by=score)
    print(queue.first())
"""


def test_custom_compare_stays_interleaved_with_by(tmp_path: Path) -> None:
    expected = """key 4
key 3
compare 3 4
key 2
compare 2 3
key 1
compare 1 4
compare 1 2
1
"""
    run_with_asan(tmp_path, IMPORT + CUSTOM_ORDER, expected)


def test_custom_compare_can_fail_before_the_next_rank(tmp_path: Path) -> None:
    source = CUSTOM_ORDER.replace("return self.value.compare(other.value)", "return [self.value].get(5)")
    ran = run_program(tmp_path, IMPORT + source, capture_native_output=True)
    assert ran.returncode != 0
    assert ran.stdout == "key 4\nkey 3\ncompare 3 4\n"
    assert "index 5" in ran.stderr


def test_a_tree_with_three_levels_grows_and_shrinks(tmp_path: Path) -> None:
    source = """fn main() -> Result[None, PipelineError]:
    let held = SortedMap[string, string]()
    let next: int64 = 7
    for i in range(20000):
        next := (next * 1103515245 + 12345) % 2147483648
        held.set(`k{next % 30000}`, `v{next}`)
    let copy = held.clone()
    let last = ''
    let count: int64 = 0
    for entry in held.iter():
        assert last < entry.key
        last := entry.key
        count += 1
    assert count == held.len()
    let keys = held.keys()
    for index, key in keys:
        if index % 3 != 0:
            assert held.remove(key) == copy.get(key)
    for index, key in keys:
        assert (key in held) == (index % 3 == 0)
    loop held.len() > 0:
        held.pop_first()
        held.pop()
    print(`{copy.keys() == keys} {copy.len() == count} {held.first()} {held.to_list()}`)
    return Ok(None)
"""
    run_with_asan(tmp_path, IMPORT + source, "true true None []\n")


CHANGES = {
    "Deque[int32]([1, 2, 3])": ["append(4)", "append_first(4)", "pop()", "pop_first()", "set(1, 9)", "clear()"],
    "PriorityQueue[int32]([1, 2, 3])": ["add(4)", "pop()", "clear()"],
    "SortedMap[int32, int32]({1: 1, 2: 2, 3: 3})": ["set(4, 4)", "remove(3)", "pop()", "pop_first()", "clear()"],
    "SortedSet[int32]({1, 2, 3})": ["add(4)", "remove(3)", "pop()", "clear()"],
}


@pytest.mark.parametrize(
    ("made", "change"), [(made, change) for made, changes in CHANGES.items() for change in changes]
)
def test_a_change_during_a_loop_is_an_error(tmp_path: Path, made: str, change: str) -> None:
    source = f"""fn main() -> Result[None, PipelineError]:
    let held = {made}
    for item in held:
        held.{change}
    return Ok(None)
"""
    ran = run_program(tmp_path, IMPORT + source, capture_native_output=True)
    assert ran.returncode != 0
    assert "source mutated during iteration" in ran.stdout + ran.stderr


@pytest.mark.parametrize("use", ["set('c', 3)", "get('a')", "get('a', 0)", "remove('b')", "clear()"])
def test_a_use_of_a_cache_during_a_loop_is_an_error(tmp_path: Path, use: str) -> None:
    source = f"""fn main() -> Result[None, PipelineError]:
    let cache = LruCache[string, int32]()
    cache.set('a', 1)
    cache.set('b', 2)
    for entry in cache:
        cache.{use}
    return Ok(None)
"""
    ran = run_program(tmp_path, IMPORT + source, capture_native_output=True)
    assert ran.returncode != 0
    assert "source mutated during iteration" in ran.stdout + ran.stderr


def test_a_loop_without_a_change_gives_every_item(tmp_path: Path) -> None:
    source = """fn main() -> Result[None, PipelineError]:
    for item in Deque[string](['a', 'b']):
        print(item)
    for index, item in SortedSet[string]({'b', 'a'}):
        print(`{index} {item}`)
    for entry in SortedMap[string, int32]({'b': 1, 'a': 2}).iter():
        print(`{entry.key} {entry.value}`)
        break
    let total = 0
    for item in PriorityQueue[int32]([3, 1, 2]):
        total += item
    print(total)
    return Ok(None)
"""
    run_with_asan(tmp_path, IMPORT + source, "a\nb\n0 a\n1 b\na 2\n6\n")


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("Deque[int32]([1, 2]).get(2)", "Deque.get: index 2 out of range for length 2"),
        ("Deque[int32]([1, 2]).set(-1, 0)", "Deque.set: index -1 out of range for length 2"),
        ("Deque[int32](limit=-1)", "limit >= 0"),
        ("LruCache[int32, int32](limit=0)", "limit > 0"),
    ],
)
def test_a_wrong_index_or_limit_ends_the_program(tmp_path: Path, line: str, message: str) -> None:
    ran = run_program(tmp_path, f"{IMPORT}fn main() -> None:\n    {line}\n", capture_native_output=True)
    assert ran.returncode != 0
    assert message in ran.stderr


# Each part takes well under a second. With a cost that grows with the size, it would take minutes.
MANY = """fn main() -> None:
    let line = Deque[int64]()
    for i in range(int64(200000)):
        line.append(i)
        line.append_first(i)
    let total: int64 = 0
    loop line.len() > 0:
        total += (line.pop_first() ?? 0) - (line.pop() ?? 0)
    let queue = PriorityQueue[int64](by=lambda value => value * 7919 % 200003)
    let sorted = SortedMap[int64, int64]()
    let cache = LruCache[int64, int64](limit=100000)
    for i in range(int64(200000)):
        queue.add(i)
        sorted.set(i * 7919 % 200003, i)
        cache.set(i, i)
    loop queue.len() > 0:
        assert queue.pop() == sorted.pop_first()?.value
    print(`{total} {sorted.len()} {cache.len()} {cache.get(99999)} {cache.get(100000)}`)
"""


def test_the_cost_does_not_grow_with_the_size(tmp_path: Path) -> None:
    ran = run_program(tmp_path, IMPORT + MANY, capture_native_output=True)
    assert ran.stdout == "0 0 100000 None 100000\n"


# Every collection in generic code, which gets the types only from the calls in `main`.
GENERIC = """\
effect Ask:
    fn ask() -> int32:
        ...

fn smallest[T: Comparable](items: list[T]) -> Option[T]:
    let queue = PriorityQueue[T](items)
    return queue.pop()

fn first_by[T, K: Comparable](items: list[T], by: Callable[T, K]) -> Option[T]:
    return PriorityQueue[T](items, by=by).pop()

fn nested[T: Comparable](items: list[T]) -> Option[T]:
    fn inner() -> Option[T]:
        return PriorityQueue[T](items, descending=true).pop()
    let least = lambda => PriorityQueue[T](items).pop()
    assert least() == smallest(items)
    return inner()

fn waiting[T: Comparable](item: T, queue: PriorityQueue[T] = PriorityQueue[T]()) -> int64:
    queue.add(item)
    return queue.len()

async fn later[T: Comparable](items: list[T]) -> Option[T]:
    return PriorityQueue[T](items).pop()

fn asked[T: Comparable](item: T) -> int64 & {Ask}:
    let queue = PriorityQueue[T]()
    for _i in range(perform Ask.ask()):
        queue.add(item)
    return queue.len()

class Store[K: Comparable, V]:
    queue: PriorityQueue[K] = PriorityQueue[K]()
    sorted: SortedMap[K, V] = SortedMap[K, V]()
    keys: SortedSet[K] = SortedSet[K]()
    recent: Deque[V] = Deque[V](limit=1)
    cache: LruCache[K, V] = LruCache[K, V](limit=1)

    pub fn put(self, key: K, value: V) -> None:
        self.queue.add(key)
        self.sorted.set(key, value)
        self.keys.add(key)
        self.recent.append(value)
        self.cache.set(key, value)

    pub fn least(self, items: list[K]) -> Option[K]:
        return PriorityQueue[K](items).pop()

    pub fn show(self) -> None:
        print(`{self.queue.pop()} {self.sorted.values()} {self.keys.to_list()}`)
        print(`{self.recent.to_list()} {self.cache.to_map()}`)

fn different[K: Comparable, V](items: map[K, V]) -> list[K]:
    let found = SortedSet[K]()
    for entry in SortedMap[K, V](items).to_list():
        found.add(entry.key)
    return found.to_list()

fn newest[K, V](key: K, value: V) -> string:
    let cache = LruCache[K, V](limit=1)
    cache.set(key, value)
    return `{Deque[V]([value, value], limit=1).to_list()} {cache.get(key)}`

fn placed[T, K: Comparable](items: list[T], by: Callable[T, K]) -> list[T]:
    items.sort(by=by)
    return items

fn position[T: Comparable](items: list[T], item: T) -> Option[int64]:
    items.sort()
    return items.search(item)

async fn main() -> None:
    print(`{smallest([3, 1, 2])} {smallest(['b', 'a'])}`)
    print(`{first_by([3, 1, 2], lambda n => 0 - n)} {first_by(['cc', 'b'], lambda s => s.len())}`)
    print(`{nested([3, 1, 2])} {nested(['b', 'a'])}`)
    print(`{waiting(1)} {waiting('s')}`)
    print(await later(['b', 'a']))
    let count = handle asked('q'):
        effect Ask.ask():
            return resume 2
    print(count)
    let numbers = Store[int32, string]()
    numbers.put(2, 'two')
    numbers.put(1, 'one')
    numbers.show()
    let names = Store[string, int32]()
    names.put('b', 2)
    print(names.least(['z', 'y']))
    names.show()
    let keys = different({4: 'a', 3: 'b'})
    print(`{keys} {newest('k', 5)}`)
    print(`{placed(['cc', 'b'], lambda s => s.len())} {position(['x', 'w'], 'x')}`)
"""


@pytest.mark.parametrize("by_module", [False, True])
def test_generic_code_uses_every_collection(tmp_path: Path, by_module: bool) -> None:
    source = IMPORT + GENERIC
    if by_module:
        source = re.sub(r"\b(Deque|LruCache|PriorityQueue|SortedMap|SortedSet)\[", r"collections.\1[", GENERIC)
        source = f"import std.data.collections as collections\n\n{source}"
    run_with_asan(
        tmp_path,
        source,
        "1 a\n3 b\n3 b\n1 1\na\n2\n1 [one, two] [1, 2]\n[one] {1: one}\ny\nb [2] [b]\n[2] {b: 2}\n"
        "[3, 4] [5] 5\n[b, cc] 1\n",
    )
