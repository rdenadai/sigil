# `std.data.collections`: More Collections

**Status: implemented.**

| Type | For |
|---|---|
| `PersistentVector`, `PersistentMap`, `PersistentSet` | keep every old version: undo, snapshots |
| [`Deque`](#deque) | adding and taking at both ends: a queue, the last 100 lines |
| [`PriorityQueue`](#priorityqueue) | always the smallest item next |
| [`SortedMap`, `SortedSet`](#sortedmap-and-sortedset) | keys in order, and questions such as "between" |
| [`MultiMap`](#multimap) | several values for one key: headers, the parameters of a URL |
| [`LruCache`](#lrucache) | a limited number of results, which forgets what was not used for longest |

The persistent collections never change. The others are objects whose content changes, and they
have [some rules in common](#rules-of-the-collections-that-change).

Lists, arrays, tuples, sets, and maps need no import: see
[Collections](../../02-intermediate/01-collections.md#which-one-to-use). For numbers in rows and columns, see
[Matrices](../../02-intermediate/11-matrices.md).

## Persistent collections

`PersistentVector`, `PersistentMap`, and `PersistentSet` never change. A method such
as `set` or `append` returns a new version, and the old one stays as it was:

```sigil
from std.data.collections import PersistentVector

fn main() -> None:
    let original = PersistentVector[int64]([10, 20, 30])
    let updated = original.set(1, 99)
    let extended = updated.append(40)
    print(original.to_list())
    print(updated.to_list())
    print(extended.to_list())
```

This prints `[10, 20, 30]`, `[10, 99, 30]`, and `[10, 99, 30, 40]`. Run
[`23-persistent-collections.sl`](../../../examples/02-intermediate/23-persistent-collections.sl)
for an undo history built this way, for a map and a set, and for the state of a
program in a record.

Use it for undo, for snapshots of a state, or to pass a value to code that must
not change it. When only the last version matters, a
[list, map, or set](../../02-intermediate/01-collections.md) is faster.

## `PersistentVector`

`PersistentVector[T](../items)` takes the elements of a list. Later changes to that
list do not reach the vector. The type is always written, also for an empty one:
`PersistentVector[string](../[])`. The three collections have a `default()`, an empty one, for
generic code that asks for `Default`.

```text
fn len() -> int64
fn get(index: int64) -> T
fn get(index: int64, fallback: T) -> T
fn last() -> Option[T]
fn set(index: int64, value: T) -> PersistentVector[T]
fn append(value: T) -> PersistentVector[T]
fn pop() -> PersistentVector[T]
fn equals(other: PersistentVector[T]) -> bool
fn contains(value: T) -> bool
fn to_list() -> list[T]
fn to_string() -> string
fn iter() -> Iterator[T]
fn reversed() -> Iterator[T]
```

- `len(vector)`, `value in vector`, `for value in vector`, `reversed(vector)`, and
  `[...vector]` work too. `contains` compares each element.
- `last` gives `None` for an empty vector.
- `pop` returns the vector without its last element. It does not return the
  element: read it with `last` first. An empty vector stays empty.
- `to_list` returns a new list.
- `iter` reads one element at a time, for a
  [loop or a pipeline](../../04-expert/07-iterators.md). A loop over an iterator
  needs a function that returns `Result[..., PipelineError]` or `Result[..., Error]`; a loop over
  `to_list()` does not.

`get` without a fallback and `set` stop the program when the index is out of range, as a list does:

```text
Runtime error: PersistentVector.get: index 3 out of range for length 3
```

## `PersistentMap`

`PersistentMap[K, V](../items)` takes the entries of a map. The keys follow the rules
of `map` keys: a list, for example, is not accepted.

```text
fn len() -> int64
fn contains(key: K) -> bool
fn get(key: K) -> Option[V]
fn get(key: K, fallback: V) -> V
fn set(key: K, value: V) -> PersistentMap[K, V]
fn remove(key: K) -> PersistentMap[K, V]
fn equals(other: PersistentMap[K, V]) -> bool
fn to_map() -> map[K, V]
fn to_string() -> string
fn iter() -> Iterator[Entry[K, V]]
```

```sigil
from std.data.collections import PersistentMap

fn main() -> Result[None, PipelineError]:
    let before = PersistentMap[string, int32]({'tea': 5})
    let after = before.set('tea', 4)
    print(before.get('tea', 0))
    for name, count in after:
        print(`{name}: {count}`)
    return Ok(None)
```

This prints `5` and `tea: 4`.

- `get(key)` gives `None` for a missing key, as a `map` does.
- `remove` returns the map without the key, not the value that the key had. A
  missing key gives the same map.
- `iter` gives entries with `key` and `value`, like a `map`.
- `iter` and `to_map` do not keep the order in which the keys were added. A
  program must not depend on the order.

## `PersistentSet`

`PersistentSet[T](../items)` takes the values of a set. The values follow the rules of
map keys, so a list is not accepted:

```text
fn len() -> int64
fn contains(value: T) -> bool
fn add(value: T) -> PersistentSet[T]
fn remove(value: T) -> PersistentSet[T]
fn equals(other: PersistentSet[T]) -> bool
fn to_set() -> set[T]
fn to_string() -> string
fn iter() -> Iterator[T]
```

`add` and `remove` return the set, not whether it changed; ask `contains` first.
The order is free, as for `PersistentMap`.

## Equality and printing

`==` compares the content: the elements of a vector in order, the entries of a
map, or the values of a set, each with `==`. `a.equals(b)` is the same operation, and
`in`, `contains`, and `assert a == b` use it. It
reads every element, also when the two share most of them. `is` tells whether they
are one object.

One of them can be a map key or a set element when its own elements can, so a
`PersistentVector[string]` is accepted and a `PersistentVector[list[int32]]` is not.

`print` shows only the name of the type, also inside a record. Print `to_list()`,
`to_map()`, or `to_set()`.

## Many updates

A loop can build a collection with one update after another:

```sigil
from std.data.collections import PersistentVector

fn squares(count: int64) -> PersistentVector[int64]:
    let found = PersistentVector[int64](../[])
    for i in range(count):
        found := found.append(i * i)
    return found

fn main() -> None:
    print(squares(4).to_list())
```

This prints `[0, 1, 4, 9]`. The assignment drops the old version, so `append` reuses its
memory when nothing else holds it. The same is true for the other updates in the form
`x := x.set(...)`, also for a field: `self.items := self.items.append(...)`. If
another variable, record, or list holds the old version, it stays as it was and the update
copies the parts that change. The result is the same; only the time differs.

When you have all the elements in a list, `PersistentVector[int64](../items)` is faster.

## Elements

The versions of a collection share their elements. If an element can change, such as
a list or an object, a change to it shows in every version that holds it. Use
numbers, strings, records, or other persistent vectors to rule that out.

## In a record or a tuple

A record is a good place for the state of a program. Each update makes a new record,
which shares everything that did not change with the old one:

```sigil
from std.data.collections import PersistentMap, PersistentVector

record State:
    stock: PersistentMap[string, int32]
    log: PersistentVector[string]

fn sell(state: State, name: string) -> State:
    let left = state.stock.get(name, 0) - 1
    return State { stock: state.stock.set(name, left), log: state.log.append(name) }

fn main() -> None:
    let before = State { stock: PersistentMap({'tea': 5}), log: PersistentVector([]) }
    let after = sell(before, 'tea')
    print(`{before.stock.get('tea', 0)} {after.stock.get('tea', 0)}`)
    print(after == before)
```

This prints `5 4` and `false`.

Records, [enums](../../03-advanced/08-enums.md), and tuples keep a frozen copy of what they hold. When the elements cannot
change, as here, that copy is the collection itself and costs nothing. When they can,
as in a `PersistentVector[list[int32]]`, the record keeps frozen copies of all the
elements, as it does for a list of lists. A record field cannot have objects as
elements (error `E0381`), but a tuple can hold them.

A vector holds any type that a list can hold, and a map any value that a `map` can
hold.

## Cost

A vector is a tree with up to 32 children per node, and an update copies only the
nodes on the way to one element: four short lists for 100,000 elements. `get`,
`set`, `append`, and `pop` therefore take almost the same time for a large vector as
for a small one, and a new version needs little memory. `equals`, `to_list`, and
building from a list read every element.

Choose by what a program does with the old versions:

| The program | Use |
|---|---|
| needs only the last version | a `list`: `get` and `set` take a few nanoseconds, and those of a vector 50 to 150 |
| keeps versions that differ in a few elements: undo, snapshots | a `PersistentVector`: a version of 32,768 numbers with one change adds 2 KiB in 2 microseconds, and a clone of the list 260 KiB in 185 |
| keeps versions that differ in more than about one element in a hundred, spread over the collection | a `list` and `clone`: the vector then copies most of its nodes, which takes longer and can need more memory |

When nothing else holds a vector, `v := v.set(i, x)` changes it in place, so a run of updates
makes no copies. After a version is kept, only the first change of each node copies it.
Elements next to each other share nodes, so changes in one part of a vector cost less.

A map or a set is a tree of the same width, ordered by the hash of the keys, with
the same costs. Building one from a `map` or a `set` fills its nodes in place, so it is
much faster than adding the entries one by one. Keys that somebody chooses to share one
hash cost a little more each, and not a search through all of them.

## `MultiMap`

`MultiMap[K, V]` keeps several values for one key:

```sigil
from std.data.collections import MultiMap

fn main() -> None:
    let headers = MultiMap[string, string]({'accept': ['text/html', 'text/plain']})
    headers.add('cookie', 'theme=dark')
    headers.add('cookie', 'lang=pt')
    print(headers.get('accept'))
    print(headers.get('referer', 'none'))
    print(headers.get_all('cookie'))
```

This prints `text/html`, `none`, and `[theme=dark, lang=pt]`. Run
[`29-multi-map.sl`](../../../examples/02-intermediate/29-multi-map.sl) for more.

`MultiMap[K, V]()` is empty. A map of lists fills it, and the lists are copied. The keys follow
the rules of `map` keys.

```text
fn add(key: K, value: V) -> None
fn get(key: K) -> Option[V]
fn get_all(key: K) -> list[V]
fn set(key: K, value: V) -> None
fn remove(key: K) -> list[V]
fn len() -> int64
fn contains(key: K) -> bool
fn clear() -> None
fn equals(other: MultiMap[K, V]) -> bool
fn to_list() -> list[Entry[K, V]]
fn to_string() -> string
fn iter() -> Iterator[Entry[K, V]]
```

- `get(key)` gives the first value, or `None`. `get(key, fallback)` gives a `V`: the fallback
  when there is no value.
- `get_all` gives a new list with all values, empty when there is none.
- `set` puts one value in place of all others, and `remove` takes all of them out and gives them.
- `len(m)` counts the values, not the keys. `key in m` tests a key.
- `for key in m` gives each key once, and `for key, value in m` each value with its key.
  `to_list()` and `iter()` give one entry for each value. The keys come in the order in which they
  were added, each with all its values, in their order.
- `==` compares the content: the same keys, each with the same values in the same order. The order
  of the keys does not count, as for a `map`.

## `Deque`

`Deque[T]` adds and takes at both ends, and both cost the same for any size. A list is slow at its
front.

```sigil
from std.data.collections import Deque

fn main() -> None:
    let line = Deque[string](../['Ana'])
    line.append('Bia')
    line.append_first('Zoe')
    print(line.pop_first())
    print(line.to_list())

    let last = Deque[int32](../limit=3)
    for number in 1..=5:
        last.append(number)
    print(last.to_list())
```

This prints `Zoe`, `[Ana, Bia]`, and `[3, 4, 5]`. `Deque[T](items=[], limit=0)` starts with the items
of a list. With a `limit`, a new item pushes out the one at the other end; 0 means no limit.

```text
fn append(value: T) -> None
fn append_first(value: T) -> None
fn pop() -> Option[T]
fn pop_first() -> Option[T]
fn first() -> Option[T]
fn last() -> Option[T]
fn get(index: int64) -> T
fn set(index: int64, value: T) -> None
fn len() -> int64
fn contains(value: T) -> bool
fn clear() -> None
fn equals(other: Deque[T]) -> bool
fn to_list() -> list[T]
fn to_string() -> string
fn reversed() -> Iterator[T]
fn iter() -> Iterator[T]
```

- `pop` and `pop_first` take an item out; `first` and `last` leave it there. All four give `None` for
  an empty `Deque`.
- `get(index)` and `set` take a position from the front, and stop the program for a wrong one, as in
  a list. `get(index, fallback)` gives the fallback then.

A search that visits the near places first, "breadth-first", needs a queue:

```sigil
from std.data.collections import Deque

fn reachable(roads: map[string, list[string]], start: string) -> list[string]:
    let seen = {start}
    let next = Deque[string](../[start])
    let found: list[string] = []
    loop next.len() > 0:
        let place = next.pop_first() ?? ''
        found.append(place)
        for other in roads.get(place, []):
            if seen.add(other):
                next.append(other)
    return found

fn main() -> None:
    print(reachable({'home': ['shop', 'park'], 'shop': ['park', 'port']}, 'home'))
```

This prints `[home, shop, park, port]`. With `next.pop()` it goes as far as it can first,
"depth-first".

## `PriorityQueue`

`PriorityQueue[T]` always gives the smallest item next. `by` says what to compare:

```sigil
from std.data.collections import PriorityQueue

record Job:
    name: string
    due: int32

fn main() -> None:
    let jobs = PriorityQueue[Job](by=lambda job => job.due)
    jobs.add(Job { name: 'backup', due: 9 })
    jobs.add(Job { name: 'email', due: 2 })
    print(jobs.pop())
    print(jobs.len())
```

This prints `Job { name: email, due: 2 }` and `1`. In full, it is
`PriorityQueue[T](items=[], by=..., descending=false)`. Write the type of the items: they do not
decide it. Without `by`, the items themselves need [an order](../../03-advanced/02-protocols.md#order).

```text
fn add(item: T) -> None
fn pop() -> Option[T]
fn first() -> Option[T]
fn len() -> int64
fn contains(item: T) -> bool
fn clear() -> None
fn equals(other: PriorityQueue[T]) -> bool
fn to_list() -> list[T]
fn to_string() -> string
fn iter() -> Iterator[T]
```

- Of two equal items, the one that came first comes out first. `descending=true` gives the largest
  item first.
- `by` runs once for each item, when it is added. It performs no effect.
- `to_list()` and a loop give the items in no order. Take them out with `pop` for that.
- Two queues are equal when they would give equal items in the same order.
- There is no `clone`, because a function such as `by` has no copy. No class can extend it.

Dijkstra's search for the lowest cost goes on from the cheapest place that it knows:

```sigil
from std.data.collections import PriorityQueue

record Stop:
    place: string
    cost: int32

fn costs(roads: map[string, list[Stop]], start: string) -> map[string, int32]:
    let best: map[string, int32] = {}
    let next = PriorityQueue[Stop]([Stop { place: start, cost: 0 }], by=lambda stop => stop.cost)
    loop next.len() > 0:
        let stop = next.pop() ?? Stop { place: start, cost: 0 }
        if stop.place not in best:
            best.set(stop.place, stop.cost)
            for road in roads.get(stop.place, []):
                next.add(Stop { place: road.place, cost: stop.cost + road.cost })
    return best

fn main() -> None:
    let home = [Stop { place: 'park', cost: 7 }, Stop { place: 'shop', cost: 2 }]
    print(costs({'home': home, 'shop': [Stop { place: 'park', cost: 3 }]}, 'home'))
```

This prints `{home: 0, shop: 2, park: 5}`.

## `SortedMap` and `SortedSet`

They are a map and a set in the order of their keys, which need
[an order](../../03-advanced/02-protocols.md#order). They also answer what is between two keys:

```sigil
from std.data.collections import SortedMap, SortedSet

fn main() -> None:
    let sales = SortedMap[string, int32]({'2026-12-24': 70, '2026-11-02': 5, '2026-12-01': 12})
    for entry in sales.between('2026-12-01', '2027-01-01'):
        print(`{entry.key}: {entry.value}`)
    print(sales.first())
    print(SortedSet[string]({'maria', 'ana', 'marcos'}).starting_with('mar'))
```

This prints `2026-12-01: 12`, `2026-12-24: 70`, `(2026-11-02, 5)`, and `[marcos, maria]`.

`SortedMap[K, V](../items={})` starts with the entries of a map:

```text
fn get(key: K) -> Option[V]
fn set(key: K, value: V) -> None
fn remove(key: K) -> Option[V]
fn first() -> Option[Entry[K, V]]
fn last() -> Option[Entry[K, V]]
fn pop_first() -> Option[Entry[K, V]]
fn pop() -> Option[Entry[K, V]]
fn between(start: K, end: K) -> list[Entry[K, V]]
fn starting_with(prefix: K) -> list[Entry[K, V]]
fn keys() -> list[K]
fn values() -> list[V]
fn len() -> int64
fn contains(key: K) -> bool
fn clear() -> None
fn equals(other: SortedMap[K, V]) -> bool
fn to_list() -> list[Entry[K, V]]
fn to_map() -> map[K, V]
fn to_string() -> string
fn reversed() -> Iterator[Entry[K, V]]
fn iter() -> Iterator[Entry[K, V]]
```

`SortedSet[T](../items={})` starts with the values of a set:

```text
fn add(value: T) -> bool
fn remove(value: T) -> bool
fn first() -> Option[T]
fn last() -> Option[T]
fn pop_first() -> Option[T]
fn pop() -> Option[T]
fn between(start: T, end: T) -> list[T]
fn starting_with(prefix: T) -> list[T]
fn len() -> int64
fn contains(value: T) -> bool
fn clear() -> None
fn equals(other: SortedSet[T]) -> bool
fn to_list() -> list[T]
fn to_string() -> string
fn reversed() -> Iterator[T]
fn iter() -> Iterator[T]
```

- `pop_first` and `pop` take out the smallest and the largest one; `first` and `last` leave it there.
- `between(start, end)` has `start` and not `end`.
- `starting_with(prefix)` is only for keys that are a `string`. It completes what somebody types.
- Two keys are the same when they are equal in order. For objects, that is a `compare` that gives 0,
  and `equals` does not count.
- Each operation on one key reads a few nodes of a tree, also for a million keys.

## `LruCache`

`LruCache[K, V]` keeps a limited number of entries. A new one pushes out the one that was not used for
longest:

```sigil
from std.data.collections import LruCache

fn main() -> None:
    let pages = LruCache[string, string](../limit=2)
    pages.set('/', 'home')
    pages.set('/about', 'about us')
    print(pages.get('/'))
    pages.set('/news', 'news')
    print(pages.get('/about', 'forgotten'))
```

This prints `home` and `forgotten`. Without a number, the limit is 1000.

```text
fn get(key: K) -> Option[V]
fn set(key: K, value: V) -> None
fn remove(key: K) -> Option[V]
fn len() -> int64
fn contains(key: K) -> bool
fn clear() -> None
fn equals(other: LruCache[K, V]) -> bool
fn to_map() -> map[K, V]
fn to_string() -> string
fn iter() -> Iterator[Entry[K, V]]
```

- `get` and `set` count as a use, and `key in cache` does not. So a `get` during a loop over the cache
  is a change of it.
- `to_map()` and a loop start with the entry that was not used for longest.

## Rules of the collections that change

- `len(x)`, `value in x`, and `x == other` work for all of them. `in` tests the keys of a map.
- `print(x)` and `string(x)` show the elements of these and of the persistent collections, as for a list, set or
  map. A `PriorityQueue` shows the order of `pop`.
- `sum`, `min`, `max`, `some` and `every` read them through their iterator, so the result is a `Result`.
  `reversed(x)` reads a `Deque`, `SortedSet` or `SortedMap` from its end.
- `get(key, fallback)` gives a plain value: the fallback when there is none.
- A loop over the object is a [loop over an iterator](../../04-expert/07-iterators.md): its function
  returns `Result[..., PipelineError]`, and a change of the collection during the loop is an error.
  Loop over `to_list()` or `to_map()` to avoid both.
- A loop over `SortedMap`, `MultiMap`, `LruCache`, or `PersistentMap` gives the keys, and with two
  names each key with its value, as for a `map`: `for month, count in sales`. A list or another
  collection that is a value is frozen there: change it with `get`, or loop over `to_map()`.
  `for entry in sales.iter()` gives entries with `key` and `value`.
- Two names can mean one collection. `clone()` gives an independent copy, when its content has one.
- None of them can be a key, a field of a record, or a message to a worker. Send `to_list()`.

Run [`38-more-collections.sl`](../../../examples/02-intermediate/38-more-collections.sl) for all of them.

[Standard library](../README.md)

Designed in: [SEP-053: Persistent Collections](../../../proposals/053-persistent-collections.md), [SEP-079: One Rule for `get` and `remove`](../../../proposals/079-one-rule-for-get-and-remove.md), [SEP-080: More Collections](../../../proposals/080-more-collections.md).
