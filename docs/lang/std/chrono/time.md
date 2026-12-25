# `std.chrono.time`: Durations, Clocks and Time Limits

**Status: implemented.**

`std.chrono.time` measures how long something takes, reads the clock of the system, waits, and
sets a limit for a Task:

```sigil
import std.chrono.time as time

async fn main() -> None:
    let start = time.monotonic()
    await time.sleep(time.milliseconds(250))
    print(start.elapsed() >= time.seconds(0.25))   # true
```

| Type | It is |
|---|---|
| `Duration` | a length of time, such as `1.5s` |
| `Instant` | a moment to measure from |
| `Timestamp` | a moment in the history of the world: seconds since 1970, in UTC |

Run [`25-time.sl`](../../../examples/02-intermediate/25-time.sl) for a complete program, and
[`21h-time-limits.sl`](../../../examples/04-expert/21h-time-limits.sl) for time limits.

## `Duration`

```text
fn hours(count: float64) -> Duration
fn minutes(count: float64) -> Duration
fn seconds(count: float64) -> Duration
fn milliseconds(count: float64) -> Duration
fn microseconds(count: float64) -> Duration
fn nanoseconds(count: int64) -> Duration
```

These functions of the module make a duration. Its methods with the same names read it
in the unit you want:

```text
static fn default() -> Duration
fn hours() -> float64
fn minutes() -> float64
fn seconds() -> float64
fn milliseconds() -> float64
fn microseconds() -> float64
fn nanoseconds() -> int64
fn times(count: int64) -> Duration
fn to_string() -> string
```

```sigil
let pause = time.minutes(1) + time.seconds(30)
print(pause)                          # 90s
print(pause.minutes())                # 1.5
print(pause.times(2))                 # 180s
print(time.seconds(1) - pause)        # -89s
print(time.milliseconds(1.5) < pause) # true
```

- Durations add, subtract, compare, and work as the key of a map. They can be negative.
- A duration holds whole nanoseconds, so `nanoseconds()` is exact, and the functions
  that take a fraction round to the nearest one.
- The longest one is 292 years. A longer result stops the program, like an integer that
  overflows.
- The text has every digit, in `s`, `ms`, `us`, or `ns`. `default()` is `0ns`.

## Measuring: `Instant`

```text
fn monotonic() -> Instant
```

```text
fn elapsed() -> Duration
fn since(earlier: Instant) -> Duration
fn plus(duration: Duration) -> Instant
```

`monotonic()` reads a clock that only moves forward, so `elapsed()` is right even when
someone sets the clock of the computer. To limit work that is not async, compare two
instants:

```sigil
let limit = time.monotonic().plus(time.seconds(5))
loop time.monotonic() < limit:
    step()
```

An `Instant` has no date, and means nothing in another program. The clock stops while
the computer is suspended.

## The date: `Timestamp`

```text
fn now() -> Timestamp
fn at(since_epoch: Duration) -> Timestamp
```

```text
fn since_epoch() -> Duration
fn since(earlier: Timestamp) -> Duration
fn plus(duration: Duration) -> Timestamp
```

`now()` reads the clock of the system. To store a moment, write
`now().since_epoch().nanoseconds()`, and read it back with
`time.at(time.nanoseconds(stored))`. For days, months, and
time zones, use [`std.chrono.date`](date.md).

Someone can set this clock, also backwards, so use an `Instant` to measure. The two
types do not mix:

```sigil
time.now().since(time.monotonic())
# error[E0307]: Argument 1 expects Timestamp, got Instant
```

A function that needs the date is easy to test when it takes the date as a parameter:

```sigil
fn expired(created: time.Timestamp, now: time.Timestamp) -> bool:
    return now.since(created) > time.hours(24)

test 'a day is enough':
    let created = time.at(time.seconds(0))
    assert not expired(created, created.plus(time.hours(24)))
    assert expired(created, created.plus(time.hours(25)))
```

## Waiting

```text
async fn sleep(duration: Duration) -> None
```

Other Tasks run while one sleeps. The wait is never shorter than the duration, and one
of zero or less only lets the other ready Tasks run first.

Only `sleep` needs `await`. The clocks answer at once, in an `async fn` and in any other
function. `elapsed` includes the time in which the Task waited:

```sigil
async fn measured(pause: time.Duration) -> time.Duration:
    let start = time.monotonic()
    await time.sleep(pause)
    return start.elapsed()

async fn main() -> None:
    let start = time.monotonic()
    let first = spawn(measured(time.milliseconds(50)))
    let second = spawn(measured(time.milliseconds(50)))
    print((await first) + (await second))   # a little over 100ms
    print(start.elapsed())                  # a little over 50ms
```

## Time limits: `timeout`

```text
async fn timeout[T](work: Task[T], limit: Duration) -> Result[T, TimeoutError]

record TimeoutError:
    message: string
```

```sigil
match await time.timeout(report(), time.seconds(5)):
    Ok(text) => print(text)
    Err(error) => print(error.message)   # no result after 5s
```

The work can be any Task: a call of an `async fn`, a read from the network, a wait for a
child process. At the limit it is cancelled: it stops at its `await`, and its `finally`
blocks run before `timeout` returns. The Task that called `timeout` goes on, with a
`TimeoutError`.

Work that can fail has a `Result` of its own, inside the other one:

```sigil
async fn answer(client: TcpStream) -> Result[None, Error]:
    let read = try await time.timeout(net.read(client, 1024), time.seconds(10))   # TimeoutError
    let data = try read                                                           # NetError
    return Ok(None)
```

- For one limit over several steps, write them in one `async fn` and pass its Task.
- The Tasks that the work spawned go on after the limit. To stop them too, give `timeout` a
  [group](../concurrent/tasks.md#a-limit-for-the-whole-group).
- When the caller is cancelled, so is the work, also when something else still holds it.
  When something else cancels the work, the caller is cancelled too, as with `await`.
- The limit starts when `timeout` is spawned or awaited. With zero or less, only work that
  has already ended gives `Ok`.
- Work that computes without an `await` cannot be stopped. It holds the thread, and
  `timeout` gives its result when it is done. Such work belongs in a [worker](../concurrent/worker.md).

## Where the clocks do not work

A [`pure`](../../04-expert/12-pure-functions.md) function and
[`comptime`](../../04-expert/18-comptime.md) cannot read a clock or sleep; durations work in
both. An object of these types does not go to another [worker](../concurrent/worker.md): send its
`nanoseconds()`.

[Standard library](../README.md)

Designed in: [SEP-060: Time and Random Numbers](../../../proposals/060-time-and-random.md), [SEP-068: Time Limits for Tasks](../../../proposals/068-time-limits.md).
