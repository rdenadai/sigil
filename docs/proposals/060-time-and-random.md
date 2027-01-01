---
sep: 060
status: implemented
proposed: 2026-12-24
approved: 2026-12-24
implemented: 2026-12-24
superseded-by:
categories: [system, numerical-computing]
depends-on: [042]
related: [054, 067, 068]
---
# Time and Random Numbers

> **Status:** implemented.

**Guide:** [`std.chrono.time`](../lang/std/chrono/time.md), [`std.numbers.random`](../lang/std/numbers/random.md). **Example:** [`25-time.sl`](../examples/02-intermediate/25-time.sl), [`26-random.sl`](../examples/02-intermediate/26-random.sl).

## Motivation

A Sigil program cannot measure how long its work takes, and cannot read the date of
the system. The `io.sleep` of that time took a number, and nothing in the call said that
it meant milliseconds.

There are no random numbers either. A game or a simulation has to write its own
generator, where the usual remainder favors the low numbers, and a token has no safe
source at all.

## `std.chrono.time`

```sigil
import std.chrono.time as time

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

It is the only way to wait. The older `io.sleep(milliseconds)` of
[SEP-040](040-concurrent-executor-and-async-io.md) could fail only for a negative number, so
its `Result` asked each caller for a `try` that never did anything. It went away when a
discarded `Result` became an error ([SEP-018](018-result-and-try.md)).

## `std.numbers.random`

```sigil
import std.numbers.random as random

fn main() -> None:
    let rng = random.seeded(42)
    print(rng.int_between(1, 6))   # 2, in every run
```

| Name | Meaning |
|---|---|
| `seeded(seed: int64)` | an `Rng` whose values the seed decides |
| `from_system()` | an `Rng` with a seed from the system |
| `secure_bytes(count: int64)` | `Result[list[byte], RandomError]`, from `getrandom` |

There is no hidden generator for the whole program: a test that wants the same values
could not trust it, and two Tasks would change the values of each other.

### `Rng`

| Method | Result |
|---|---|
| `int_between(low, high)` | an `int64`; both ends are included |
| `float()` | a `float64` in [0, 1), a multiple of 2^-53 |
| `bool()` | `true` or `false` |
| `choice(items)` | one element of a list |
| `shuffle(items)` | nothing; the list changes in place |
| `sample(items, count)` | a new list with the elements of `count` different places |

`choice` of an empty list, a `count` under zero or over the length, and a `low` over
`high` break a contract ([SEP-047](047-design-by-contract.md)): they are mistakes of the
program, like an index out of range, and the message shows the call.

To let a class declare `float` and `bool`, the grammar accepts these two type names as
names of methods, as it did with `set`. A call could already use them.

### The values of a seed

The values are part of the language: a later version may add methods, and does not
change what a seed gives. A test holds them.

- The generator is xoshiro256** by Blackman and Vigna. The four words of its state are
  the first four values of SplitMix64 from the seed. The runner of property tests
  ([SEP-054](054-property-based-testing.md)) uses the same pair. Its copy is in C, because
  it also records and replays what it draws.
- `int_between` draws 64 bits, keeps as many low bits as `high - low` needs, and draws
  again while the number is over `high - low`. Every number has the same chance, which a
  remainder does not give. On average it draws less than twice. For a range of more than
  2^63 numbers it draws until the 64 bits are a number of the range.
- `float` is the high 53 bits divided by 2^53, and `bool` is the highest bit.
- `choice` takes the place `int_between(0, n - 1)`. `shuffle` swaps each place, from the
  last to the second, with `int_between(0, place)`. `sample` copies the list and swaps
  each of its first `count` places with `int_between(place, n - 1)`.

### Secrets

An `Rng` is not for secrets: a few values are enough to compute the others. So
`secure_bytes` is a function of the module, no method of `Rng` returns bytes, and the
guide says it before anything else. The `reason` of its error
([SEP-061](061-errors-of-the-standard-library.md)) is `InvalidArgument` for a negative
count and `Unavailable` when the system refuses. `main` can return a `RandomError`.
`from_system` stops the program in that case, since a program can do nothing about it.

## In async functions

Both modules work the same in an `async fn`, an async method, and a spawned Task. There
is one set of names, with no async copy of it:

```sigil
import std.numbers.random as random
import std.chrono.time as time
from std.numbers.random import RandomError, Rng
from std.chrono.time import Duration

async fn roll(rng: Rng, pause: Duration) -> int64:
    let first = rng.int_between(1, 6)
    await time.sleep(pause)
    return first + rng.int_between(1, 6)

async fn main() -> Result[None, RandomError]:
    let start = time.monotonic()
    let red = spawn(roll(random.seeded(1), time.milliseconds(50)))
    let blue = spawn(roll(random.seeded(2), time.milliseconds(50)))
    print((await red) + (await blue))
    print(start.elapsed())                       # about 50ms: both waited together
    print((try random.secure_bytes(16)).len())   # 16
    return Ok(None)
```

- `sleep` is the only function that waits, so it is the only one that needs `await`. While
  one Task sleeps, the others run. A function that is not async cannot sleep.
- The clocks, `Duration`, every method of `Rng`, `from_system`, and `secure_bytes` answer
  at once. They need no `await`, and none of them has the effect `Blocking`.
- `elapsed` measures real time: it includes the time in which the Task waited and others
  ran.
- An `Instant` and an `Rng` keep their values across an `await`.
- Two Tasks can share an `Rng`. A call always finishes before another Task runs, so no
  value is lost or drawn twice, but which Task gets which value depends on the order in
  which they run. For the same values in every run, give each Task its own `seeded`
  generator, as above.

## Rules for both modules

- Reading a clock, `from_system`, and `secure_bytes` work outside of the program. `pure`
  functions ([SEP-046](046-pure-functions.md)) and `comptime`
  ([SEP-051](051-compile-time-execution.md)) refuse them. Durations are plain values: both
  accept them.
- A method of an `Rng` changes it, so a pure function cannot draw from a parameter. A
  generator that the function makes with `seeded` is its own, and its values are always the
  same, so `pure` and `comptime` accept that.
- `Duration`, `Instant`, `Timestamp`, and `Rng` are classes, so a value of them does not go
  to another worker ([SEP-045](045-workers-and-isolates.md)). Send
  `duration.nanoseconds()`, or a seed for each worker.
- There is no clock to replace in a test. A function that depends on the time takes the
  `Timestamp` or the `Duration` as a parameter, and the test gives it one.

## Implementation notes

- The modules are `.sl` files. C code only reads the clocks (`src/runtime/std/chrono/clock.c`)
  and starts the timer (`sigil_io_sleep_for` in `src/runtime/std/files/io.c`, which reads the
  only field of a `Duration`).
- A program links the event loop only when it uses `sleep`.
- `Rng` is Sigil code. `+` and `*` of an `int64` stop the program when the result does not
  fit, so the module adds and multiplies in parts. A draw takes about 0.1 us, and 0.04 us
  with `--optimize`. C code only calls `getrandom` (`src/runtime/std/numbers/entropy.c`).

## Not included

- Calendar dates, time zones, and parsing or printing dates: [SEP-067](067-dates.md).
- A clock that a test can replace, and timers that repeat.
- Dividing a `Duration`: use `nanoseconds()`.
- Other distributions, choices with weights, and reading or storing the state of an `Rng`.
  A seed is what a program stores.

## See also

- [SEP-040: Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [SEP-042: Standard Library Modules](042-standard-library-modules.md)
- [SEP-054: Property-Based Testing](054-property-based-testing.md)
- [SEP-058: Core Protocols](058-core-protocols.md)

## Revision history

### Update — 2026-12-28

- Indexed time and randomness under system and numerical APIs and linked consumers of
  clocks and seeded streams.
