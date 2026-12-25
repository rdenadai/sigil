# `std.collections`: More Collections

**Status: implemented.**

| Type | For |
|---|---|
| `PersistentVector`, `PersistentMap`, `PersistentSet` | keep every old version: undo, snapshots |
| [`MultiMap`](#multimap) | several values for one key: headers, the parameters of a URL |

## Persistent collections

`PersistentVector`, `PersistentMap`, and `PersistentSet` never change. A method such
as `set` or `append` returns a new version, and the old one stays as it was:

```sigil
from std.collections import PersistentVector

fn main() -> None:
    let original = PersistentVector[int64]([10, 20, 30])
    let updated = original.set(1, 99)
    let extended = updated.append(40)
    print(original.to_list())
    print(updated.to_list())
    print(extended.to_list())
```

This prints `[10, 20, 30]`, `[10, 99, 30]`, and `[10, 99, 30, 40]`. Run
[`23-persistent-collections.sl`](../../examples/02-intermediate/23-persistent-collections.sl)
for an undo history built this way, for a map and a set, and for the state of a
program in a record.

Use it for undo, for snapshots of a state, or to pass a value to code that must
not change it. When only the last version matters, a
[list, map, or set](../02-intermediate/01-collections.md) is faster.

## `PersistentVector`

`PersistentVector[T](items)` takes the elements of a list. Later changes to that
list do not reach the vector. The type is always written, also for an empty one:
`PersistentVector[string]([])`. The three collections have a `default()`, an empty one, for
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
  [loop or a pipeline](../04-expert/07-iterators.md). A loop over an iterator
  needs a function that returns `Result[..., PipelineError]` or `Result[..., Error]`; a loop over
  `to_list()` does not.

`get` without a fallback and `set` stop the program when the index is out of range, as a list does:

```text
Runtime error: PersistentVector.get: index 3 out of range for length 3
```

## `PersistentMap`

`PersistentMap[K, V](items)` takes the entries of a map. The keys follow the rules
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
fn iter() -> Iterator[Entry[K, V]]
```

```sigil
from std.collections import PersistentMap

fn main() -> Result[None, PipelineError]:
    let before = PersistentMap[string, int32]({'tea': 5})
    let after = before.set('tea', 4)
    print(before.get('tea', 0))
    for entry in after.iter():
        print(`{entry.key}: {entry.value}`)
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

`PersistentSet[T](items)` takes the values of a set. The values follow the rules of
map keys, so a list is not accepted:

```text
fn len() -> int64
fn contains(value: T) -> bool
fn add(value: T) -> PersistentSet[T]
fn remove(value: T) -> PersistentSet[T]
fn equals(other: PersistentSet[T]) -> bool
fn to_set() -> set[T]
fn iter() -> Iterator[T]
```

`add` and `remove` return the set, not whether it changed; ask `contains` first.
The order is free, as for `PersistentMap`.

## Equality and printing

`==` compares the content: the elements of a vector in order, the entries of a
map, or the values of a set, each with `==`. `a.equals(b)` is the same operation, and
`in`, `contains`, and `assert_eq` use it. It
reads every element, also when the two share most of them. `is` tells whether they
are one object.

One of them can be a map key or a set element when its own elements can, so a
`PersistentVector[string]` is accepted and a `PersistentVector[list[int32]]` is not.

`print` shows only the name of the type, also inside a record. Print `to_list()`,
`to_map()`, or `to_set()`.

## Many updates

A loop can build a collection with one update after another:

```sigil
from std.collections import PersistentVector

fn squares(count: int64) -> PersistentVector[int64]:
    let found = PersistentVector[int64]([])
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

When you have all the elements in a list, `PersistentVector[int64](items)` is faster.

## Elements

The versions of a collection share their elements. If an element can change, such as
a list or an object, a change to it shows in every version that holds it. Use
numbers, strings, records, or other persistent vectors to rule that out.

## In a record or a tuple

A record is a good place for the state of a program. Each update makes a new record,
which shares everything that did not change with the old one:

```sigil
from std.collections import PersistentMap, PersistentVector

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

Records, [enums](../03-advanced/08-enums.md), and tuples keep a frozen copy of what they hold. When the elements cannot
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

A map or a set is a tree of the same width, ordered by the hash of the keys, with
the same costs. Building one from a `map` or a `set` fills its nodes in place, so it is
much faster than adding the entries one by one.

## `MultiMap`

`MultiMap[K, V]` keeps several values for one key. Unlike the persistent collections, it is an
object whose content changes:

```sigil
from std.collections import MultiMap

fn main() -> None:
    let headers = MultiMap[string, string]({'accept': ['text/html', 'text/plain']})
    headers.add('cookie', 'theme=dark')
    headers.add('cookie', 'lang=pt')
    print(headers.get('accept'))
    print(headers.get('referer', 'none'))
    print(headers.get_all('cookie'))
```

This prints `text/html`, `none`, and `[theme=dark, lang=pt]`. Run
[`29-multi-map.sl`](../../examples/02-intermediate/29-multi-map.sl) for more.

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
fn iter() -> Iterator[Entry[K, V]]
```

- `get(key)` gives the first value, or `None`. `get(key, fallback)` gives a `V`: the fallback
  when there is no value.
- `get_all` gives a new list with all values, empty when there is none.
- `set` puts one value in place of all others, and `remove` takes all of them out and gives them.
- `len(m)` counts the values, not the keys. `key in m` tests a key.
- `to_list()` and a loop give one entry for each value. The keys come in the order in which they
  were added, each with all its values, in their order.
- `==` compares the content: the same keys, each with the same values in the same order. The order
  of the keys does not count, as for a `map`.
- A loop over the object is a [loop over an iterator](../04-expert/07-iterators.md): its function
  returns `Result[..., PipelineError]`, and a change of the `MultiMap` during the loop is an error.
  Loop over `to_list()` to avoid both.
- `clone()` gives an independent copy. A `MultiMap` cannot be a key or a field of a record.

[Standard library](README.md)

Designed in: [SEP-053: Persistent Collections](../../proposals/053-persistent-collections.md), [SEP-079: One Rule for `get` and `remove`](../../proposals/079-one-rule-for-get-and-remove.md), [SEP-080: More Collections](../../proposals/080-more-collections.md).
