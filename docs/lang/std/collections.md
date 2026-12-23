# `std.collections`: Persistent Collections

**Status: partial.** `PersistentVector` works. `PersistentMap` and
`PersistentSet` do not exist yet.

A `PersistentVector` is a sequence that never changes. `set`, `append`, and `pop`
return a new version, and the old one stays as it was:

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
for an undo history built this way.

Use it for undo, for snapshots of a state, or to pass a value to code that must
not change it. When only the last version matters, a
[list](../02-intermediate/01-collections.md) is faster.

## `PersistentVector`

`PersistentVector[T](items)` takes the elements of a list. Later changes to that
list do not reach the vector. The type is always written, also for an empty one:
`PersistentVector[string]([])`.

```text
fn len() -> int64
fn get(index: int64) -> T
fn last() -> Option[T]
fn set(index: int64, value: T) -> PersistentVector[T]
fn append(value: T) -> PersistentVector[T]
fn pop() -> PersistentVector[T]
fn equals(other: PersistentVector[T]) -> bool
fn to_list() -> list[T]
fn iter() -> Iterator[T]
```

- `len(vector)` works too.
- `last` gives `None` for an empty vector.
- `pop` returns the vector without its last element. It does not return the
  element: read it with `last` first. An empty vector stays empty.
- `to_list` returns a new list.
- `iter` reads one element at a time, for a
  [loop or a pipeline](../04-expert/07-iterators.md). A loop over an iterator
  needs a function that returns `Result[..., PipelineError]`; a loop over
  `to_list()` does not.

`get` and `set` stop the program when the index is out of range, as a list does:

```text
Runtime error: PersistentVector.get: index 3 out of range for length 3
```

## Equality and printing

`equals` compares the lengths and then each pair of elements with `==`. `==`
between two vectors only tells whether they are the same object, as for every
class. So `equals` is false for two vectors that hold different vectors with the
same content.

`print` takes no vector. Print `vector.to_list()`.

## Elements

The versions of a vector share their elements. If an element can change, such as
a list or an object, a change to it shows in every version that holds it. Use
numbers, strings, records, or other persistent vectors to rule that out.

`T` can be any type that a list can hold.

## Cost

A vector is a tree with up to 32 children per node, and an update copies only the
nodes on the way to one element: four short lists for 100,000 elements. `get`,
`set`, `append`, and `pop` therefore take almost the same time for a large vector as
for a small one, and a new version needs little memory. `equals`, `to_list`, and
building from a list read every element.

[Standard library](README.md)

Designed in: [SEP-053: Persistent Collections](../../proposals/053-persistent-collections.md).
