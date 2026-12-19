# Async and Await

**Availability: partial.** [SEP-023](../../proposals/023-async-await.md)
defines the accepted language design. Async programs compile and run on a
single-threaded Task executor; Linux is the tested platform. `std.io` offers
timers and line input. Files, `std.net`, and Windows support come later with
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md).

An `async fn` call returns a cold `Task[T]`: its body starts when the Task is
awaited or passed to builtin `spawn`. `await` yields `T` without blocking the
one thread that runs Sigil Tasks. It binds like `try`, so write
`(await t) + 1` to await only `t`. `await` works only inside `async fn` and
never in `finally` or inside a `handle` expression; `spawn` works only inside
`async fn`; `cancel(task)` works anywhere. A cancelled Task stops at its next
`await` and runs its due `finally` blocks. Failures of domain operations remain explicit in
`Task[Result[T, E]]`. An `Err` from a spawned child that is never awaited
remains unobserved data; `async main` waits for cleanup but does not fail
implicitly.

```sigil
async fn square(value: int32) -> int32:
    return value * value

async fn main() -> None:
    let first = spawn(square(3))
    print(await first)
    let _ = square(4)
```

Calling an async function and dropping the Task as a statement is error
`E0309`, since the body would never run: await it, spawn it, or write
`let _ = ...`. `async fn f() -> T` has the same type as `fn f() -> Task[T]`,
so either form can override, witness, or be passed as the other. There are no
async lambdas. Task values can be stored and captured, but have no `==`, cannot
be printed, and cannot be map keys or set elements. A record that holds a Task
cannot become a protocol or row value, since those compare and hash the record
they hold. Async functions and Task types cannot declare effects; handle
effects inside the async body. A `handle` waits for the Tasks spawned inside
it before it returns. If every Task is waiting and none can wake, the program
aborts with `deadlock: all tasks are waiting`.

## Waiting with `std.io`

```sigil
import std.io as io
from std.io import IoError

async fn countdown(name: string, ms: int64) -> Result[None, IoError]:
    try await io.sleep(ms)
    print(`{name} is ready`)
    return Ok(None)

async fn main() -> Result[None, IoError]:
    let tea = spawn(countdown('tea', 300))
    let toast = spawn(countdown('toast', 200))
    try await tea
    try await toast
    let line = (try await io.read_line()) ?? 'nothing'
    print(`you typed {line}`)
    return Ok(None)
```

Both countdowns wait at once, so the program takes 300 ms, not 500.

| Call | Result when awaited |
|---|---|
| `io.sleep(milliseconds)` | `Result[None, IoError]` |
| `io.read_line()` | `Result[Option[string], IoError]`, with `None` at the end of the input |

`io.sleep` gives `Err` with code `invalid_argument` for a negative duration,
and `io.sleep(0)` lets the other ready Tasks run first. Tasks that call
`io.read_line` at the same time get one line each, in order. `cancel` stops a
wait, and an input line that a cancelled Task was waiting for goes to the next
reader. A line that `io.read_line` had already delivered when the Task was
cancelled is lost with it. Use either `input()` or `io.read_line()` in a
program, not both.

`io.encode_utf8(text)` returns the bytes of a string as `list[byte]`, and
`io.decode_utf8(data)` turns bytes into a string, with `U+FFFD` in place of
invalid UTF-8. Both are ordinary functions.

`IoError` is a record with `code` and `message`. When `async main` returns it,
the program prints `io error [code]: message` to stderr and exits with
status 1.

## Names and blocking calls

`Task` and `spawn`/`cancel` are not keywords; `async`/`await` are. `input()`
carries the compiler-owned `Blocking` effect, propagated through helpers and
callables, and is rejected in async functions even when called indirectly;
await `io.read_line()` there.
`print()` stays synchronous and may block. See
[`21a-async-tasks.sl`](../../examples/04-expert/21a-async-tasks.sl) and, for
I/O with `std.io`,
[`21-async-await.sl`](../../examples/04-expert/21-async-await.sl). Synchronous
`yield` belongs to [SEP-041](../../proposals/041-generators-and-yield.md).

[Previous: Effects](01-effects.md) | [Expert](README.md) | Next: [Regions](03-regions.md)
