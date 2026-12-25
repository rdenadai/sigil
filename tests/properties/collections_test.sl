# Facts about the builtin collections that hold for every value. `tests/e2e/properties` runs this file.
from std.data.collections import MultiMap

fn copied[T](items: list[T]) -> list[T]:
    let out: list[T] = []
    for item in items:
        out.append(item)
    return out

fn reversed[T](items: list[T]) -> list[T]:
    let out = copied(items)
    out.reverse()
    return out

fn count_of(items: list[int32], wanted: int32) -> int32:
    let count = 0
    for item in items:
        if item == wanted:
            count += 1
    return count

test 'reverse twice changes nothing'(items: list[string]):
    assert_eq(reversed(reversed(items)), items)

test 'sort orders and keeps the elements'(items: list[int32]):
    let ordered = copied(items)
    ordered.sort()
    for i in range(1, ordered.len()):
        assert ordered.get(i - 1) <= ordered.get(i)
    assert_eq(ordered.len(), items.len())
    for item in items:
        assert_eq(count_of(ordered, item), count_of(items, item))

test 'sort orders floats'(items: list[float64]):
    items.sort()
    for i in range(1, items.len()):
        assert items.get(i - 1) <= items.get(i)

test 'sort does not depend on the first order'(items: list[string]):
    let other = reversed(items)
    items.sort()
    other.sort()
    assert_eq(items, other)

test 'sort with a key orders as a sort of pairs'(items: list[int32], descending: bool):
    let pairs: list[tuple[int32, int64]] = []
    for i, item in items:
        let key = item % 5
        pairs.append((descending ? key * -1 : key, i))
    pairs.sort()
    let ordered = copied(items)
    ordered.sort(by=lambda item => item % 5, descending=descending)
    for i, pair in pairs:
        let (_, place) = pair
        assert_eq(ordered.get(i), items.get(place))

test 'search finds the first position in a sorted list'(items: list[int32], other: int32):
    items.sort()
    for wanted in [other, ...items]:
        let first: Option[int64] = None
        for i in range(items.len()):
            if first is None and items.get(i) == wanted:
                first := i
        assert_eq(items.search(wanted), first)

test 'insert then remove changes nothing'(items: list[string], value: string, at: int32):
    let index = at == -2147483648 ? 0 : int64(abs(at)) % (items.len() + 1)
    let changed = copied(items)
    changed.insert(index, value)
    assert_eq(changed.len(), items.len() + 1)
    assert_eq(changed.get(index), value)
    assert_eq(changed.remove(index), value)
    assert_eq(changed, items)

test 'append then pop changes nothing'(items: list[list[int32]], value: list[int32]):
    let changed = copied(items)
    changed.append(value)
    let last = changed.pop()
    assert last is not None
    assert_eq(last ?? [], value)
    assert_eq(changed, items)

test 'a list contains what it holds'(items: list[string]):
    for item in items:
        assert items.contains(item)
        assert item in items

test 'a pipeline sees every element once'(items: list[int64]):
    let same = iter(items) |> to_list()
    assert_matches(same, Ok(_))
    let seen: list[int64] = match same:
        Ok(found) => found
        _ => []
    assert_eq(seen, items)

test 'a set holds each value once'(items: list[string]):
    let seen: set[string] = {}
    let distinct: list[string] = []
    for item in items:
        let is_new = not distinct.contains(item)
        assert_eq(seen.add(item), is_new)
        if is_new:
            distinct.append(item)
    assert_eq(seen.len(), distinct.len())
    for item in distinct:
        assert item in seen
        assert seen.remove(item)
        assert item not in seen
    assert_eq(seen.len(), int64(0))

test 'a set of tuples finds them again'(items: set[tuple[int32, string]]):
    let count: int64 = 0
    for item in items:
        assert items.contains(item)
        count += 1
    assert_eq(count, items.len())

# A map must agree with the simplest thing that behaves like one: two lists.
test 'a map and a list of pairs agree'(steps: list[tuple[bool, int8, string]]):
    let real: map[int8, string] = {}
    let keys: list[int8] = []
    let values: list[string] = []
    for step in steps:
        let (adds, key, value) = step
        let index: int64 = -1
        for i in range(keys.len()):
            if keys.get(i) == key:
                index := i
        if adds:
            real.set(key, value)
            if index < 0:
                keys.append(key)
                values.append(value)
            else:
                values.set(index, value)
        else:
            let removed = real.remove(key)
            assert_eq(removed is not None, index >= 0)
            if index >= 0:
                assert_eq(removed ?? '?', values.remove(index))
                keys.remove(index)
        assert_eq(real.len(), keys.len())
    assert_eq(real.keys(), keys)
    assert_eq(real.values(), values)
    for i in range(keys.len()):
        assert_eq(real.get(keys.get(i), '?'), values.get(i))

test 'equal maps do not depend on order'(source: map[string, int32]):
    let names = source.keys()
    names.reverse()
    let again: map[string, int32] = {}
    for name in names:
        again.set(name, source.get(name, 0))
    assert_eq(again, source)

test 'float keys are found'(source: map[float64, int32]):
    for key in source.keys():
        assert source.contains(key)

test 'arrays keep what is set'(items: array[string, 4], value: string):
    items.set(2, value)
    assert_eq(items.get(2), value)
    assert items.contains(value)
    assert_eq(items.len(), int64(4))

test 'optional values keep what they hold'(items: list[Option[char]], pairs: list[tuple[char, int32]], mixed: list[Union[int32, string, bool]]):
    assert_eq(copied(items), items)
    assert_eq(copied(pairs), pairs)
    assert_eq(copied(mixed).len(), mixed.len())
    for pair in pairs:
        let (letter, number) = pair
        assert_eq((letter, number), pair)

test 'results keep what they hold'(items: list[Result[string, int32]]):
    let good: int64 = 0
    let bad: int64 = 0
    for item in items:
        match item:
            Ok(text) => good += 1
            Err(code) => bad += 1
    assert_eq(good + bad, items.len())

# A `MultiMap` must agree with a list of its pairs. The keys come in the order of their first value.
test 'a multimap and a list of pairs agree'(steps: list[tuple[int8, int8, string]]):
    let real = MultiMap[int8, string]()
    let pairs: list[tuple[int8, string]] = []
    for step in steps:
        let (action, wide, value) = step
        let key = wide % 4
        let held: list[string] = []
        let others: list[tuple[int8, string]] = []
        for pair in pairs:
            let (name, text) = pair
            if name == key:
                held.append(text)
            else:
                others.append(pair)
        if action % 4 == 0:
            assert_eq(real.remove(key), held)
            pairs := others
        else if action % 4 == 1:
            real.set(key, value)
            others.append((key, value))
            pairs := others
        else:
            real.add(key, value)
            pairs.append((key, value))
        assert_eq(real.len(), pairs.len())
        let found = real.get_all(key)
        let same: list[string] = []
        for pair in pairs:
            let (name, text) = pair
            if name == key:
                same.append(text)
        assert_eq(found, same)
        assert_eq(key in real, same.len() > 0)
        assert_eq(real.get(key), same.len() > 0 ? same.get(0) : None)
        assert_eq(real.get(key, '?'), same.len() > 0 ? same.get(0) : '?')
        assert_eq(real.to_list().len(), pairs.len())
        for entry in real.to_list():
            assert (entry.key, entry.value) in pairs
        let copy = real.clone()
        assert_eq(copy, real)
        copy.add(key, value)
        assert copy != real
