---
sep: 079
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [collections]
depends-on: [009]
related: [063, 080]
---

# One Rule for `get` and `remove`

> **Status:** implemented. Answers #193. Completes [SEP-009](009-collections.md).

**Guide:** [Collections](../lang/02-intermediate/01-collections.md#look-up-a-position-or-a-key). **Example:** [`08j-get-and-remove.sl`](../examples/02-intermediate/08j-get-and-remove.sl).

## Motivation

`get` of a list stops the program when the position is wrong, and `get` of a map wants a fallback.
`remove` of a list gives the value, that of a set a `bool`, and that of a map an `Option`. Each
has a reason, but no page says it, and a new collection has nothing to follow.

## The rule

**A wrong position is a mistake in the program. A missing key is an answer.**

| You ask by | When it is not there |
|---|---|
| position, in a list, an array, or a tuple | the program stops, with the position and the length |
| key, in a map | `None`, or your fallback |
| value, in a set | `false` |
| the end, as `pop` | `None`: whether something is left is an ordinary question |

A collection that never changes, such as `PersistentMap`, follows the same rule for `get`. Its
other methods give the new version instead.

## Proposal

The table was true before this SEP except for two calls, which it adds:

```sigil
fn main() -> None:
    let stock = {'pen': 3}
    print(stock.get('pen'))              # 3
    print(stock.get('ink'))              # None
    print(stock.get('ink', 0))           # 0

    let items = [10, 20]
    print(items.get(1))                  # 20
    print(items.get(5, 0))               # 0
```

| Call | Before | Now |
|---|---|---|
| `map.get(key)` | an error, except when the values are an `Option` | `Option[V]` |
| `list.get(index, fallback)`, also for an array and a tuple of any length | an error | `T`: the fallback for a position that is not there |

- `map.get(key)` of a map whose values are an `Option` stays as it is: one `None`, not one inside
  the other ([SEP-063](063-json.md)). Ask `key in map` to tell a missing key from a stored `None`.
- `PersistentMap.get(key)` and `PersistentVector.get(index, fallback)` are the same. A `PersistentMap` or a
  `MultiMap` whose values are an `Option` gives one `None` too. In a generic function, where the type of
  the values is a parameter `V`, the result is an `Option[V]` for any `V`.
- A position below zero is not there. It does not count from the end.
- The fallback is always computed, as in `map.get` today. Use `??` when that is expensive:
  `stock.get('ink') ?? count_again()`.

The second parameter has the name `fallback` everywhere. `map.get` called it `default`, against its own
documentation, so a call that wrote `default=` changes. Nothing else changes for older programs.

### For new collections

- By position: `get`, `set`, `insert`, and `remove`, which stop the program.
- By key: `get(key)`, `get(key, fallback)`, `set`, and `remove(key)` with an `Option`.
- By value: `add` and `remove` with a `bool`, and `in`.
- From an end: `pop`, `pop_first`, `first`, and `last` with an `Option`.

## Implementation notes

- `map.get(key)` reads into an empty slot, and the status of the runtime says whether it is a value. With
  a fallback, the slot holds that first. `list.get(index, fallback)` does the same, and is a check of the
  position and a read, without a call, for numbers.
- The classes of `std.data.collections` declare the form with a fallback as a private `get_or`, as in
  [SEP-080](080-more-collections.md#implementation-notes).
- A method read as a value, `stock.get` without parentheses, keeps its form of before: with the fallback for a
  map, and without it for a list. A lambda gives the other one.
- Tests: each collection of the table, with a value that is there, one that is not, and an empty
  collection; ownership of the fallback under ASan. The guide gets the table.

## Alternatives considered

- **`Option` for `list.get`.** The type would say it, but each `items.get(i)` in a loop would need
  a `??`, for something that is a mistake.
- **`list.remove` with an `Option`.** The same.
- **Other names**, such as `try_get`. Two names for one question.

## Decisions

| Question | Decision |
|---|---|
| `list.get(index, fallback)`, or leave lists as they are? | add it: it is what `map.get` does |

## Revision history

### Update — 2026-12-28

- Linked lookup and removal behavior to the original collection contract and later
  container APIs.
