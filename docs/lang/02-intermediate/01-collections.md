# Collections

**Status: implemented.** See [SEP-009](../../proposals/009-collections.md).

Choose a collection based on how the program finds an item: by position in a
list, by key in a map, or by membership in a set. Use an array when the length
belongs in the type or a tuple when positions can hold different types. Sigil
can infer element types from values, and collections can hold other collections.

| Collection | Shape | Typical literal |
|---|---|---|
| List | Variable-length sequence | `[1, 2, 3]` |
| Array | Fixed-length sequence | `![1, 2, 3]` with `array[int32, 3]` |
| Tuple | Fixed heterogeneous sequence | `(1, 'one')` |
| Set | Unique values | `{1, 2, 3}` with `set[int32]` |
| Map | Key/value association | `{1: 'one'}` with `map[int32, string]` |

Empty collection literals usually need annotations. For example, `{}` has no
elements to tell the compiler whether you want a set or a map. Map keys and
set elements must be hashable; records can be keys when their fields are
hashable.

## Look Up a Position or a Key

```sigil
fn main() -> None:
    let values: list[int32] = [7]
    values.append(35)
    let counts: map[int32, int32] = {1: 10}
    counts.set(2, 20)
    print(values.get(0))
    print(values.get(1))
    print(counts.get(2, 0))
```

These calls print `7`, `35`, and `20` on separate lines. `append` adds `35` at
position 1, because the first list position is 0. The map call uses `2` as a
key; the second argument, `0`, is the value to return if the key is missing.

See [`08a-collection-operations.sl`](../../examples/02-intermediate/08a-collection-operations.sl)
for both operations, or the
[temperature series](../temperature-monitor.md#2-filter-a-series) to build a
new list from a filter.

## Current Operations

| Type | Available now | Current limitation |
|---|---|---|
| `array[T, N]` | `len()`, `get(index)`, `set(index, value)`, `contains(value)`, direct iteration | Length is fixed at compile time. |
| `list[T]` | `append(value)`, `len()`, `get(index)`, direct iteration | Operation matrix is still expanding. |
| `set[T]` | `len()`, `contains(value)`, direct iteration | Do not rely on list-style members such as `append` or `get`. |
| `map[K, V]` | `get(key, fallback)`, `set(key, value)`, `len(value)`, `iter(value)` | Iteration yields insertion-ordered `Entry[K, V]` values. |
| `tuple[...]` | Fixed tuples include `()`, `(value,)`, and [destructuring with `...rest`](../../proposals/033-surface-ergonomics.md); nonempty variadic tuples support `(head, ...tail)` and `iter(value)` | A variadic tail has type `Option[tuple[T, ...]]`; direct iteration of fixed tuples is incomplete. |

## Conversion

**Status: implemented.** See [SEP-009](../../proposals/009-collections.md#implicit-conversion).

You can pass a collection where a wider element type is expected. Sigil copies
it and converts each element, so the two collections are independent:

```sigil
fn main() -> None:
    let small: list[int32] = [3, 4]
    let wide: list[int64] = small
    small.append(5)
    print(wide)
```

This prints `[3, 4]`. When the types are equal there is no copy: both names refer
to the same collection. In a loop, convert a large collection once and reuse the
result, because each conversion copies every element. See
[`08d-collection-conversions.sl`](../../examples/02-intermediate/08d-collection-conversions.sl).

Keys must stay different after a conversion. A `set[int64]` is not accepted as a
`set[float64]`, because two large integers can become the same floating-point
number. Convert each key with an explicit cast, such as `float64(key)`.

## Printing and Iteration

`print` supports homogeneous primitive collections for numeric, boolean, byte,
character, and string values. Supported map forms include homogeneous numeric
and boolean maps plus `map[string, int32]` and `map[int32, string]`. Heterogeneous
aggregate formatting is still incomplete. Fixed and variadic tuples containing
`complex` support native lowering.

Arrays, lists, and sets can be consumed by `for`; arrays also support
`iter(array)`. Ranges and strings have their own iteration rules; maps support
`iter(map)` and yield immutable entries. The runtime manages collection values across aliases and returns, but source-level
`linear`, `affine`, regions, moves, and borrow syntax are not available.

See [`08c-collection-lifetimes.sl`](../../examples/02-intermediate/08c-collection-lifetimes.sl)
for aliases and returned collections, and
[`08-collections.sl`](../../examples/02-intermediate/08-collections.sl)
for examples of each collection literal.

## Combine Lists

List spread inserts the elements of another list instead of adding that list
as one nested element. In `[first, ...more, last]`, Sigil evaluates and copies
each contribution into the new list from left to right. Spread sources must
have compatible element types, such as `list[int32]` and `list[int64]` in a
`list[int64]` destination. See
[SEP-033](../../proposals/033-surface-ergonomics.md) and
[`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

## Ownership Direction

Current code generation retains and releases managed collection values when
they are assigned, returned, nested, or stored in supported aggregate values.
That is an implementation guarantee, not a user-visible ownership type system.

[Intermediate](README.md) | Next: [Ranges](02-ranges.md)
Iterator invalidation and lazy consumption are described in
[SEP-028](../../proposals/028-iterator-values-and-consumption.md) and
[SEP-029](../../proposals/029-lazy-pipeline-operations.md).
