# `std.data.collections` against a list or a map that does the same slowly. `tests/e2e/properties` runs this file.
# Coverage: docs/examples/02-intermediate/38-more-collections.sl
from std.data.collections import Deque, LruCache, PriorityQueue, SortedMap, SortedSet

fn small(value: int32) -> int32:
    return value % 40

test 'a Deque is a list with two ends'(steps: list[tuple[int8, int8]], limit: int32):
    let most = int64(limit % 6)
    most := most < 0 ? int64(0) : most
    let line = Deque[int32](limit=most)
    let model: list[int32] = []
    for step in steps:
        let (kind, value) = step
        if kind % 7 == 0:
            assert_eq(line.pop(), model.pop())
        else if kind % 7 == 1:
            assert_eq(line.pop_first(), model.pop_first())
        else if kind % 7 == 2 and model.len() > 0:
            let index = int64(value) % model.len()
            index := index < 0 ? index + model.len() : index
            assert_eq(line.get(index), model.get(index))
            line.set(index, value)
            model.set(index, value)
        else if kind % 7 == 3:
            line.append_first(value)
            model.insert(0, value)
            if most > 0 and model.len() > most:
                model.pop()
        else:
            line.append(value)
            model.append(value)
            if most > 0 and model.len() > most:
                model.pop_first()
        assert_eq(line.to_list(), model)
        assert_eq(line.len(), model.len())
        assert_eq(line.first(), model.len() == 0 ? None : model.get(0))
        assert_eq(line.last(), model.len() == 0 ? None : model.get(model.len() - 1))
    assert line == Deque[int32](model)

fn rank(item: tuple[int32, int64]) -> int32:
    let (first, _) = item
    return first

test 'a PriorityQueue takes out what a stable sort puts first'(items: list[int32], descending: bool):
    let queue = PriorityQueue[tuple[int32, int64]](by=rank, descending=descending)
    let model: list[tuple[int32, int64]] = []
    for index, item in items:
        queue.add((small(item), index))
        model.append((small(item), index))
        if index % 3 == 2:
            model.sort(by=rank, descending=descending)
            assert_eq(queue.first(), model.get(0))
            assert_eq(queue.pop(), model.pop_first())
    model.sort(by=rank, descending=descending)
    assert_eq(queue.len(), model.len())
    for item in model:
        assert_eq(queue.pop(), item)
    assert queue.pop() is None

fn sorted_entries(model: map[int32, int32]) -> list[Entry[int32, int32]]:
    let entries: list[Entry[int32, int32]] = []
    let keys = model.keys()
    keys.sort()
    for key in keys:
        entries.append((key, model.get(key, 0)))
    return entries

test 'a SortedMap is a map in the order of its keys'(steps: list[tuple[int8, int8]], start: int32, end: int32):
    let held = SortedMap[int32, int32]()
    let model: map[int32, int32] = {}
    for step in steps:
        let (kind, key) = step
        if kind % 3 == 0:
            assert_eq(held.remove(small(key)), model.remove(small(key)))
        else:
            held.set(small(key), kind)
            model.set(small(key), kind)
        assert_eq(held.len(), model.len())
    let entries = sorted_entries(model)
    assert_eq(held.to_list(), entries)
    assert_eq(held.to_map(), model)
    assert held == SortedMap[int32, int32](model)
    let inside: list[Entry[int32, int32]] = []
    for entry in entries:
        if small(start) <= entry.key < small(end):
            inside.append(entry)
    assert_eq(held.between(small(start), small(end)), inside)

test 'a large SortedMap stays in order while it shrinks'(seed: int64, descending: bool):
    let held = SortedMap[int64, int64]()
    let model: map[int64, int64] = {}
    let next = seed % 2147483648
    for i in range(1500):
        next := (next * 1103515245 + 12345) % 2147483648
        held.set(next % 1200, next)
        model.set(next % 1200, next)
        if i > 500 and i % 2 == 0:
            let gone = next // 7 % 1200
            assert_eq(held.remove(gone), model.remove(gone))
    let keys = model.keys()
    keys.sort(descending=descending)
    for key in keys:
        assert_eq(held.get(key), model.get(key))
        let taken = descending ? held.pop() : held.pop_first()
        assert_eq(taken, (key, model.get(key, 0)))
    assert_eq(held.len(), int64(0))

test 'a SortedSet is a set in order'(items: list[string], prefix: string):
    let held = SortedSet[string]()
    let model: set[string] = {}
    for item in items:
        assert_eq(held.add(item), model.add(item))
    let ordered = [...model]
    ordered.sort()
    assert_eq(held.to_list(), ordered)
    let found: list[string] = []
    for item in ordered:
        if item.starts_with(prefix):
            found.append(item)
    assert_eq(held.starting_with(prefix), found)
    for item in items:
        assert_eq(held.remove(item), model.remove(item))

test 'a LruCache forgets what was not used for longest'(steps: list[tuple[int8, int8]]):
    let cache = LruCache[int8, int8](limit=5)
    # The keys, the one that was used last at the end
    let used: list[int8] = []
    let model: map[int8, int8] = {}
    for step in steps:
        let (kind, value) = step
        let key = value % 9
        let place: int64 = -1
        for index, other in used:
            if other == key:
                place := index
        if place >= 0:
            used.remove(place)
        if kind % 3 == 0:
            assert_eq(cache.get(key), model.get(key))
            if place >= 0:
                used.append(key)
        else if kind % 3 == 1:
            assert_eq(cache.remove(key), model.remove(key))
        else:
            cache.set(key, kind)
            model.set(key, kind)
            used.append(key)
            if used.len() > 5:
                model.remove(used.remove(0))
        assert_eq(cache.to_map(), model)
        assert_eq(cache.to_map().keys(), used)
