# `std.language.testing`: Generators for Tests

**Status: implemented.** It is part of [SEP-054](../../../proposals/054-property-based-testing.md),
whose generators for refinement types are still missing.

`std.language.testing` makes the values of [tests with parameters](../../02-intermediate/09-testing.md#property-tests).
A generator is a function that performs the effect `Draw`:

```sigil
from std.language.testing import Draw, list_of

record Point:
    x: int32
    y: int32

fn points() -> Point & {Draw}:
    return Point { x: perform Draw.int32(-100, 100), y: perform Draw.int32(-100, 100) }

fn mirrored(point: Point) -> Point:
    return Point { x: -point.x, y: point.y }

test 'mirroring twice gives the point back'(point: Point from points()):
    assert mirrored(mirrored(point)) == point

test 'mirroring keeps the count'(found: list[Point] from list_of(points)):
    let other: list[Point] = []
    for point in found:
        other.append(mirrored(point))
    assert_eq(other.len(), found.len())
```

Run [`20b-property-tests.sl`](../../../examples/02-intermediate/20b-property-tests.sl)
for a complete program.

## Draw

| Operation | Answer |
|---|---|
| `Draw.int32(low: int32, high: int32) -> int32` | a number from `low` to `high`, both included |
| `Draw.int64(low: int64, high: int64) -> int64` | the same for `int64` |
| `Draw.float64(low: float64, high: float64) -> float64` | the same for `float64`; the range must be finite |
| `Draw.bool() -> bool` | `true` or `false` |
| `Draw.size() -> int32` | how many elements a collection should get, from 0 to 100; it grows from case to case |
| `Draw.choice(count: int32) -> int32` | an index from 0 to `count - 1` |

A range with `low` above `high`, or a `count` below 1, ends the test with an error.

The answer nearest to 0 is the simplest one, then the lowest index. When a test
fails, the runner looks for simple answers that still fail, so put the plainest
case first: `false`, index 0, or a number near 0.

A generator can perform only `Draw`. It then makes the same value every time the
runner repeats a case. For an `Option[T]` or `Union[T, ...]` parameter it returns that type,
not `T`.

## Combine generators

```text
fn list_of[T](element: Callable[T] & {Draw}) -> list[T] & {Draw}
fn one_of[T](generators: list[Callable[T] & {Draw}]) -> T & {Draw}
fn frequency[T](weights: list[int32], generators: list[Callable[T] & {Draw}]) -> T & {Draw}
```

`list_of` makes a list of `Draw.size()` elements. `one_of` uses one of the
generators. `frequency` does too, but chooses the one at an index as often as its
weight says: `frequency([9, 1], [few, many])` uses `few` nine times out of ten.

Pass the function itself, without parentheses. For a generator with arguments, pass
a lambda: `list_of(lambda -> int32 & {Draw} => perform Draw.int32(1, 6))`.

## Objects left behind

```text
fn allow_cycles() -> None
```

A test fails when it leaves
[objects that nothing can reach](../../02-intermediate/09-testing.md#objects-left-behind).
`allow_cycles()` lets this test, or this case of a test with parameters, pass with them.
Outside a test it does nothing.

## Outside tests

`Draw` is an ordinary [effect](../../04-expert/01-effects.md). A program can install
its own handler, for example to build sample data. The handler must answer all six
operations.

[Standard library](../README.md)

Designed in: [SEP-054: Property-Based Testing](../../../proposals/054-property-based-testing.md), [SEP-092: Weak References](../../../proposals/092-weak-references.md).
