---
sep: 079
status: proposed
proposed: 2026-12-25
approved:
implemented:
superseded-by:
---

# One Rule for `get` and `remove`

> **Status:** proposed. Answers #193. Completes [SEP-009](009-collections.md).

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

The table is true today except for two calls, which this SEP adds:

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

| Call | Today | New |
|---|---|---|
| `map.get(key)` | an error, except when the values are an `Option` | `Option[V]` |
| `list.get(index, fallback)`, also for an array and a tuple of any length | an error | `T`: the fallback for a position that is not there |

- `map.get(key)` of a map whose values are an `Option` stays as it is: one `None`, not one inside
  the other ([SEP-063](063-json.md)). Ask `key in map` to tell a missing key from a stored `None`.
- `PersistentMap.get(key)` and `PersistentVector.get(index, fallback)` are the same.
- A position below zero is not there. It does not count from the end.
- The fallback is always computed, as in `map.get` today. Use `??` when that is expensive:
  `stock.get('ink') ?? count_again()`.

Nothing changes for programs of today.

### For new collections

- By position: `get`, `set`, `insert`, and `remove`, which stop the program.
- By key: `get(key)`, `get(key, fallback)`, `set`, and `remove(key)` with an `Option`.
- By value: `add` and `remove` with a `bool`, and `in`.
- From an end: `pop`, `pop_first`, `first`, and `last` with an `Option`.

## Implementation notes

- The type of `map.get(key)` exists since SEP-063 for some maps; the check for them goes away.
- Tests: each collection of the table, with a value that is there, one that is not, and an empty
  collection; ownership of the fallback under ASan. The guide gets the table.

## Alternatives considered

- **`Option` for `list.get`.** The type would say it, but each `items.get(i)` in a loop would need
  a `??`, for something that is a mistake.
- **`list.remove` with an `Option`.** The same.
- **Other names**, such as `try_get`. Two names for one question.

## Open questions

| Question | Recommendation |
|---|---|
| `list.get(index, fallback)`, or leave lists as they are? | add it: it is what `map.get` does |
