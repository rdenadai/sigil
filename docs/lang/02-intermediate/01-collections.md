# Collections

List literals support spread from lists: `[first, ...more, last]` creates a new
list, evaluating and copying each contribution from left to right. Spread
sources must have the inferred literal's element type. An annotated destination
can convert compatible elements, such as spreading `list[int32]` into
`list[int64]`. See
[SEP-033](../../proposals/033-surface-ergonomics.md) and
[`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

**Status: implemented.** See [SEP-009](../../proposals/009-collections.md).

Sigil provides lists, fixed-size arrays, tuples, sets, and maps. Collection
element types are explicit or inferred from their values. Collections can be
nested and can be iterated with `for`.

Native lowering of variadic tuples with `complex` elements is not yet
supported. Fixed tuples containing `complex` are supported.

| Collection | Shape | Typical literal |
|---|---|---|
| List | Variable-length sequence | `[1, 2, 3]` |
| Array | Fixed-length sequence | `![1, 2, 3]` with `array[int32, 3]` |
| Tuple | Fixed heterogeneous sequence | `(1, 'one')` |
| Set | Unique values | `{1, 2, 3}` with `set[int32]` |
| Map | Key/value association | `{1: 'one'}` with `map[int32, string]` |

```sigil
fn main() -> None:
    let numbers: list[int32] = [1, 2, 3]
    for number in numbers:
        print(number)
```

Use `array` when length is part of the type. Empty collection literals usually
need annotations because `{}` can represent a set or map. Map keys and set
values must satisfy the current hashability rules; records can be keys when
their fields are hashable.

## Current Operations

| Type | Available now | Current limitation |
|---|---|---|
| `array[T, N]` | `len()`, `get(index)`, `set(index, value)`, `contains(value)`, direct iteration | Length is fixed at compile time. |
| `list[T]` | `append(value)`, `len()`, `get(index)`, direct iteration | Operation matrix is still expanding. |
| `set[T]` | `len()`, `contains(value)`, direct iteration | Do not rely on list-style members such as `append` or `get`. |
| `map[K, V]` | `get(key, fallback)`, `set(key, value)`, `len(value)`, `iter(value)` | Iteration yields insertion-ordered `Entry[K, V]` values. |
| `tuple[...]` | Fixed tuples include `()`, `(value,)`, and [destructuring with `...rest`](../../proposals/033-surface-ergonomics.md); nonempty variadic tuples support `(head, ...tail)` and `iter(value)` | A variadic tail has type `Option[tuple[T, ...]]`; direct iteration of fixed tuples is incomplete. |

`print` supports homogeneous primitive collections for numeric, boolean, byte,
character, and string values. Supported map forms include homogeneous numeric
and boolean maps plus `map[string, int32]` and `map[int32, string]`. Heterogeneous
aggregate formatting is still incomplete.

Arrays, lists, and sets can be consumed by `for`; arrays also support
`iter(array)`. Ranges and strings have their own iteration rules; maps support
`iter(map)` and yield immutable entries. The runtime manages collection values across aliases and returns, but source-level
`linear`, `affine`, regions, moves, and borrow syntax are not available.

```sigil
fn main() -> int32:
    let values: list[int32] = [7]
    values.append(35)
    let counts: map[int32, int32] = {1: 10}
    counts.set(2, 20)
    let total = values.get(0) + values.get(1)
    return total + counts.get(1, 0) - 10
```

See the focused runnable programs
[`08a-collection-operations.sl`](../../examples/02-intermediate/08a-collection-operations.sl)
and [`08c-collection-lifetimes.sl`](../../examples/02-intermediate/08c-collection-lifetimes.sl),
as well as the original type-shape corpus
[`08-collections.sl`](../../examples/02-intermediate/08-collections.sl).

## Ownership Direction

Current code generation retains and releases managed collection values when
they are assigned, returned, nested, or stored in supported aggregate values.
That is an implementation guarantee, not a user-visible ownership type system.

[Intermediate](README.md) | Next: [Ranges](02-ranges.md)
Iterator invalidation and lazy consumption are described in
[SEP-028](../../proposals/028-iterator-values-and-consumption.md) and
[SEP-029](../../proposals/029-lazy-pipeline-operations.md).
