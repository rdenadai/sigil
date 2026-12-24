---
sep: 060
status: proposed
proposed: 2026-12-24
approved:
implemented:
superseded-by:
---
# Time and Random Numbers

> **Status:** proposed. The code of `std.time` is in the compiler and waits for the
> approval of this design.

**Guide:** [`std.time`](../lang/std/time.md). **Example:** [`25-time.sl`](../examples/02-intermediate/25-time.sl).

## Motivation

A Sigil program cannot measure how long its work takes, and cannot read the date of
the system. `io.sleep` takes a number, and nothing in the call says that it means
milliseconds.

## `std.time`

```sigil
import std.time as time

async fn main() -> None:
    let start = time.monotonic()
    await time.sleep(time.milliseconds(250))
    print(start.elapsed() >= time.seconds(0.25))   # true
```

| Name | Meaning |
|---|---|
| `Duration` | a length of time, in whole nanoseconds, with a sign |
| `Instant` | a moment of the clock that only moves forward |
| `Timestamp` | a moment of the clock of the system, counted from 1970-01-01 UTC |
| `monotonic()`, `now()` | the present `Instant`, the present `Timestamp` |
| `at(since_epoch)` | the `Timestamp` at a distance from the epoch |
| `sleep(duration)` | a Task that waits |

### `Duration`

- `hours`, `minutes`, `seconds`, `milliseconds`, and `microseconds` make one from a
  `float64`, rounded to the nearest nanosecond. The whole part of the number is
  converted on its own, so `seconds(8000000001)` is exact. `nanoseconds` takes an
  `int64`.
- The methods with the same names read it back, `nanoseconds` as the exact `int64` and
  the others as a `float64`.
- It derives `Addable`, `Subtractable`, `Negatable`, `Comparable`, `Equatable`,
  `Hashable`, and `Cloneable`, and its default is zero. `times(n)` repeats it, because an
  operator has one type on both sides ([SEP-058](058-core-protocols.md)).
- Its text has every digit and one unit, the largest that gives at least 1: `90s`,
  `1.5s`, `-250ms`, `0ns`. The largest unit is the second.
- The range is 292 years in both directions. A result outside of it stops the program,
  like any `int64` that overflows; so does a constructor that gets NaN.

### `Instant` and `Timestamp`

- `later.since(earlier)` gives a `Duration`, negative when the order is the other way.
  `moment.plus(duration)` moves a moment, and `instant.elapsed()` is the time from it
  until now.
- They are different types. Comparing one with the other, or `since` between them, is a
  type error: the two clocks have nothing in common.
- `Instant` is `CLOCK_MONOTONIC`: nobody can set it, and it stops while the computer is
  suspended. It has no number to read, because the number means nothing in another run.
- `Timestamp` is `CLOCK_REALTIME`. It can go back when someone sets the clock, so it does
  not measure work. `since_epoch()` gives the number to store, and `at` reads it.

There is no `later - earlier`. `Subtractable` asks for a result of the type of the
operands, and one exception for time is not worth a second rule for operators.

### `sleep`

`time.sleep(duration)` returns a `Task[None]`: nothing in it can fail, so it needs no
`try`. A duration of zero or less lets the other ready Tasks run first and does not wait,
which is what code that sleeps until a moment in the past expects. The timer counts
milliseconds, and the rest rounds up, so the wait is never shorter than the duration.

`io.sleep(milliseconds)` of [SEP-040](040-concurrent-executor-and-async-io.md) stays as
it is, with its `Result`.

## Rules for both modules

- Reading a clock works outside of the program. `pure` functions
  ([SEP-046](046-pure-functions.md)) and `comptime`
  ([SEP-051](051-compile-time-execution.md)) refuse it. Durations are plain values: both
  accept them.
- The types are classes, so a value of them does not go to another worker
  ([SEP-045](045-workers-and-isolates.md)). Send `duration.nanoseconds()`.
- There is no clock to replace in a test. A function that depends on the time takes the
  `Timestamp` or the `Duration` as a parameter, and the test gives it one.

## Implementation notes

- The modules are `.sl` files. C code only reads the clocks (`src/runtime/std/clock.c`)
  and starts the timer (`sigil_io_sleep_for` in `src/runtime/std/io.c`, which reads the
  only field of a `Duration`).
- A program links the event loop only when it uses `sleep`.

## Not included

- Calendar dates, time zones, and parsing or printing dates (#208).
- A clock that a test can replace, and timers that repeat.
- Dividing a `Duration`: use `nanoseconds()`.

## See also

- [SEP-040: Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [SEP-042: Standard Library Modules](042-standard-library-modules.md)
- [SEP-058: Core Protocols](058-core-protocols.md)
