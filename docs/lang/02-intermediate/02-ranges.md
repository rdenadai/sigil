# Ranges and Iteration

**Status: implemented.** See [SEP-010](../../proposals/010-ranges.md).

An exclusive range uses `..`; an inclusive range uses `..=`. Ranges are most
often consumed by `for`, including indexed loops where the index is available
alongside the value.

```sigil
fn main() -> None:
    for value in 1..=3:
        print(value)
```

See [`09-ranges.sl`](../../examples/02-intermediate/09-ranges.sl) for the
supported forms and boundary behavior. `start..stop` excludes `stop`, while
`start..=stop` includes it. Reverse bounds iterate downward: `3..0` gives `3`,
`2`, and `1`. Ranges can also be
wrapped in `Iterator[int32]` values for manual or lazy pipeline consumption;
see [iterators and lazy pipelines](../04-expert/07-iterators.md).

## Range Forms

`range` is available as a built-in producer as well as the infix syntax:

```sigil
fn main() -> None:
    for value in range(3):
        print(value)              # 0, 1, 2
    for value in range(2, 5):
        print(value)              # 2, 3, 4
    for value in range(10, 0, 0 - 2):
        print(value)              # 10, 8, 6, 4, 2
```

Range arguments are `int32` or `int64`. When one of them is `int64`, the range
is `range[int64]` and the `int32` arguments, literals included, widen, so
`for i in range(len(values))` works. Other integer types are rejected. The third
argument controls the step and must not be zero. A literal zero step is rejected during semantic analysis; a dynamic
zero step traps when the range is evaluated. A range loop accepts one binding:
indexed `for index, value` syntax applies to concrete collections and strings,
not ranges. The compiler infers ascending or descending direction for the
infix forms from their bounds.

`in` tells whether the loop would visit a number:

```sigil
fn main() -> None:
    let month: int64 = 12
    print(month in 1..=12)       # true
    print(month in 1..12)        # false: 12 is excluded
    print(month not in 0..10 and month in range(0, 20, 4))    # true
```

No range is built for a test such as `month in 1..=12`. The number and the bounds can be
integers of different sizes.

Two ranges are equal when they have the same start, stop, and step, and both include the
stop or both leave it out: `(0..3) == (0..3)` is true, and `(0..3) == (0..=2)` is false. A
range can be a map key and an element of a set.

[Previous: Collections](01-collections.md) | [Intermediate](README.md) | Next: [Pipes](03-pipes.md)

Designed in: [SEP-010: Ranges](../../proposals/010-ranges.md).
