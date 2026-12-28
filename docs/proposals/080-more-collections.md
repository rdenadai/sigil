---
sep: 080
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [collections]
depends-on: [079]
related: [053, 081]
---

# More Collections

> **Status:** implemented. Answers #346. Follows the rule of SEP-079 (#193) for `get` and `remove`.

**Guide:** [`std.data.collections`](../lang/std/data/collections.md), [list methods](../lang/02-intermediate/01-collections.md#list-methods). **Example:** [`38-more-collections.sl`](../examples/02-intermediate/38-more-collections.sl), [`29-multi-map.sl`](../examples/02-intermediate/29-multi-map.sl), [`08e-list-methods.sl`](../examples/02-intermediate/08e-list-methods.sl).

## Motivation

A list is slow at its front, a map cannot be asked for "everything between two dates", and finding
the most urgent job means a sort after each change. Programs that need this write it again and
again.

## Proposal

Six collections in `std.data.collections`, and better sorting for lists. They are made like every
object, and a literal fills them:

```sigil
from std.data.collections import Deque, PriorityQueue, SortedMap

fn main() -> None:
    let line = Deque[string]()
    line.append('Ana')
    line.append('Bia')
    print(line.pop_first())                       # Ana

    let jobs = PriorityQueue[Job](by=lambda job => job.due)
    jobs.add(Job { name: 'backup', due: 9 })
    jobs.add(Job { name: 'email', due: 2 })
    print(jobs.pop())                             # the email

    let sales = SortedMap[string, int32]({'2026-12-24': 70, '2026-11-02': 5, '2026-12-01': 12})
    for entry in sales.between('2026-12-01', '2027-01-01'):
        print(`{entry.key}: {entry.value}`)       # two lines, in order
```

| Collection | For | Cost |
|---|---|---|
| `Deque[T]` | adding and taking at both ends: a queue, the last 100 lines | the same for any size |
| `PriorityQueue[T]` | always the smallest one next | grows with the logarithm |
| `SortedMap[K, V]`, `SortedSet[T]` | keys in order, and questions such as "between" | grows with the logarithm |
| `MultiMap[K, V]` | several values for one key: headers, parameters of a URL | as a `map` |
| `LruCache[K, V]` | a limited memory of results, which forgets what was not used for longest | as a `map` |

All have `len()`, `clear()`, `value in it` (keys, for the maps), a `for` loop, `==` by content,
and `to_list()`, or `to_map()` for a map without repeated keys. A loop over one of the maps
gives the key with one name, and the key and the value with two ([SEP-006](006-control-flow.md#for)).

### `Deque`

`Deque[T](items=[], limit=0)`. With a `limit`, a new item pushes out the one at the other end.

| Method | Result |
|---|---|
| `append(value)`, `append_first(value)` | `None` |
| `pop()`, `pop_first()` | `Option[T]`: takes it out |
| `first()`, `last()` | `Option[T]`: leaves it there |
| `get(index)`, `set(index, value)` | by position, as in a list |

### `PriorityQueue`

`PriorityQueue[T](items=[], by=..., descending=false)`

| Method | Result |
|---|---|
| `add(value)` | `None` |
| `pop()` | `Option[T]`: takes out the smallest one |
| `first()` | `Option[T]`: leaves it there |

Of two that are equal, the one that came first goes first. A loop gives them in no order; take
them out for that. The value that `by` gives is computed once, when the item is added. Two queues are
equal when they would give equal items in the same order. There is no `clone`, because the function
`by` has no copy.

### `SortedMap` and `SortedSet`

They have the methods of `map` and `set`, always in the order of the keys, and:

| Method | Result |
|---|---|
| `first()`, `last()` | an `Option`: the smallest and the largest one |
| `pop_first()`, `pop()` | the same, and takes it out |
| `between(start, end)` | those from `start` to before `end` |
| `starting_with(prefix)` | for keys that are a `string`: all that begin so |

Two keys are the same when they are equal in order, so a `compare` that gives 0 decides, and not
`equals`. A `SortedMap` also has `keys()` and `values()`.

`starting_with` completes what somebody types, and is the reason why there is no `Trie`.

### `MultiMap`

| Method | Result |
|---|---|
| `add(key, value)` | `None`: one more value for the key |
| `get(key)`, `get(key, fallback)` | the first value |
| `get_all(key)` | `list[V]`, empty when there is none |
| `set(key, value)` | `None`: this value in place of all others |
| `remove(key)` | `list[V]`: takes all of them out |

- `MultiMap[K, V]({'accept': ['a', 'b']})`: a map of lists fills it, and the lists are copied. A
  key with an empty list is left out.
- `len()` counts the values. A loop with one name gives each key once. `to_list()`, `iter()`, and a
  loop with two names give each value with its key: the keys in the
  order in which they came, each with its values together. `set` keeps the place of the key.
- `==` does not look at the order of the keys, as for a `map`, but at that of the values of a key.

### `LruCache`

`LruCache[K, V](limit=1000)` has `get(key)`, `set(key, value)`, and `remove(key)` of a `map`.
`get` and `set` count as a use, and `key in cache` does not. `to_map()` and a loop start with the entry
that was not used for longest. The limit is at least 1.

### Lists

```sigil
people.sort(by=lambda person => person.age, descending=true)
let place = numbers.search(42)                    # in a sorted list
```

| New | Result |
|---|---|
| `sort(by=..., descending=false)` | sorts by a value of each item; equal ones keep their order |
| `search(value)` | `Option[int64]`: the first position of a value in a **sorted** list, found by halving |
| `pop_first()` | `Option[T]`, slow for a long list. For a queue, take a `Deque` |

`by` may give a tuple, to sort by one thing and then another. It performs no effect and cannot change
the list. A descending sort keeps the order of equal items too. `search` needs an ascending order.

### Rules

- The types that need an order take numbers, texts, tuples of them, and objects with `compare`, as
  `list.sort`. With `by`, only its result needs one.
- To change a collection while a loop reads it is the error that a list gives.
- They are objects with content that changes: two names can mean one collection, and none of them
  is a key, a part of a record, or a message to a worker. Send `to_list()`.

## What of the issue is not here

| | Why |
|---|---|
| `OrderedMap` for the order of insertion | every `map` and `set` has it |
| `RingBuffer` | a `Deque` with a `limit` |
| `Trie`, radix tree | `starting_with` |
| `BitSet`, `DisjointSet`, `IntervalTree`, `BloomFilter`, `Rope` | few programs need them; a package can bring them, with these names for the methods |
| breadth-first, depth-first, Dijkstra | ten lines with a `Deque` or a `PriorityQueue`. The guide shows them, for whatever a program calls a graph |

## Implementation notes

- In Sigil, in `std.data.collections`. `SortedMap` is a B-tree. `sort(by=)` computes each key once.
- `get(key)` gives an `Option[V]` and `get(key, fallback)` a `V`. A method of a class has one type,
  so the module declares the second one as a private `get_or`, and the compiler calls it for a
  `get` with two arguments. Only classes of `std.data.collections` have this.
- The type that `by` gives is no type parameter of `PriorityQueue[T]`, and a constructor has none of
  its own. So `PriorityQueue` is an abstract class, and the compiler writes `PriorityQueue[T](...)` as
  a call of its private static method `ranked[K: Comparable]`, with `lambda item => item` for a `by`
  that is left out. The type argument has to be written, and no class can extend it.
- The compiler accepts `starting_with` only when the keys are a `string`: the class takes every key
  with an order, so it cannot say that itself.
- A `Deque` is two lists, one for each end. When one is empty, it takes half of the other.
- Tests: random steps against a simple list or map ([SEP-054](054-property-based-testing.md)),
  ASan, and the cost for 1,000,000 items.

## Alternatives considered

- **`Deque[int32].new()`**, `push_back`, `pop_front`. Sigil makes objects with `Type(...)`, and
  lists already say `append` and `pop`.
- **Everything of the issue.** Each type is something to learn and to keep.

## Decisions

| Question | Decision |
|---|---|
| Are the six enough for the start? | yes |
| `append_first` or `prepend`? | `append_first`, next to `pop_first` |

## Not included

- Versions that never change of the new types, and collections that several workers share.

## Revision history

### Update — 2026-12-28

- Recorded the shared lookup and removal rules and linked persistent collections and
  URLs.
