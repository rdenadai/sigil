# Async and Await

**Status: implemented.** [SEP-023](../../proposals/023-async-await.md)
defines the language design. Async programs compile and run on a
single-threaded Task executor; Linux is the supported platform. `std.io` offers
timers, line input and whole-file reads and writes, `std.net` offers DNS lookups
and TCP clients, and `std.process` runs child processes. TCP servers, macOS CI
and Windows come later; see
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md).

An `async fn` call returns a cold `Task[T]`: its body starts when the Task is
awaited or passed to builtin `spawn`. `await` yields `T` without blocking the
one thread that runs Sigil Tasks. It binds like `try`, so write
`(await t) + 1` to await only `t`. `await` works only inside `async fn` and
never in `finally` or inside a `handle` expression; `spawn` works only inside
`async fn`; `cancel(task)` works anywhere. A cancelled Task stops at its next
`await` and runs its due `finally` blocks. A call it awaits directly, such as
`await work()`, is cancelled with it; a spawned Task, or one that something
else still holds, keeps running, so spawn work that must finish. The cancelled
Task's `finally` blocks run before those of the call it awaited. Failures of domain operations remain explicit in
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
| `io.read_file(path)` | `Result[list[byte], IoError]`, the whole file |
| `io.write_file(path, data)` | `Result[None, IoError]`; creates the file or replaces its content |

`io.sleep` gives `Err` with code `invalid_argument` for a negative duration,
and `io.sleep(0)` lets the other ready Tasks run first. Tasks that call
`io.read_line` at the same time get one line each, in order. `cancel` stops a
wait, and an input line that a cancelled Task was waiting for goes to the next
reader. A line that `io.read_line` had already delivered when the Task was
cancelled is lost with it. Use either `input()` or `io.read_line()` in a
program, not both: each keeps bytes the other cannot see. See
[Reading standard input](../02-intermediate/11-files.md#reading-standard-input).

`io.read_file` and `io.write_file` accept regular files only: a directory is
`is_directory`, and a pipe or a device is `invalid_argument`. `write_file` takes
a copy of `data` when it starts, so later changes to the list do not reach the
file. A cancelled write can leave part of the file written. See
[`21c-async-files.sl`](../../examples/04-expert/21c-async-files.sl).

`io.encode_utf8(text)` returns the bytes of a string as `list[byte]`, and
`io.decode_utf8(data)` turns bytes into a string, with `U+FFFD` in place of
invalid UTF-8. Both are ordinary functions.

`IoError` is a record with `code` and `message`. When `async main` returns it,
the program prints `io error [code]: message` to stderr and exits with
status 1.

## Talking to a server with `std.net`

```sigil
import std.io as io
import std.net as net
from std.net import NetError

async fn fetch(host: string, port: int32) -> Result[string, NetError]:
    let stream = try await net.connect(host, port)
    let request = `GET / HTTP/1.0\r\nHost: {host}\r\n\r\n`
    try await net.write(stream, io.encode_utf8(request))
    let answer: list[byte] = []
    loop true:
        let data = try await net.read(stream, 4096)
        if data is list[byte]:
            for value in data:
                answer.append(value)
        else:
            break
    try await net.close(stream)
    return Ok(io.decode_utf8(answer))

async fn main() -> Result[None, NetError]:
    print(try await fetch('example.com', 80))
    return Ok(None)
```

| Call | Result when awaited |
|---|---|
| `net.resolve(host)` | `Result[list[string], NetError]`, the addresses of a name |
| `net.connect(host, port)` | `Result[TcpStream, NetError]` |
| `net.read(stream, count)` | `Result[Option[list[byte]], NetError]`: 1 to `count` bytes as soon as some arrive, or `None` when the peer has finished |
| `net.write(stream, data)` | `Result[None, NetError]` when the system has taken every byte |
| `net.close(stream)` | `Result[None, NetError]` after the writes before it have ended |

One read is not one message: TCP keeps the order of the bytes, not the borders
between writes. Reads of a stream are served in order, and so are its writes;
a read and a write can wait at the same time. A read of 0 bytes returns an
empty list at once, or `None` after the end.

`net.write` copies its list when it is spawned or awaited, so you can change
the list right after `spawn(net.write(...))`. When too many earlier writes
still wait, it returns `Err` with code `backpressure` and sends nothing: await
the earlier ones, then try again. `Ok` from a write or a close means that the
system has the bytes, not that the peer read them. If it matters, read until
`None` before you close: closing with unread input makes the system drop the
connection, and with it what it had not sent yet.

`TcpStream` is an opaque type of `std.net`. You can store it in variables,
fields, and collections, capture it, and pass it around, and every copy names
the same connection. It has no constructor, no fields, no `==`, and no printed
form, and cannot be a map key or a set element. When the last copy goes away,
the connection closes by itself: pending reads end with code `closed`, and
writes that had not finished are cancelled. Call `net.close` when you need your
writes to be sent. After a close, every operation returns `Err` with code
`closed`, and another `net.close` returns the result of the first. Cancelling a
pending `net.close` closes the connection at once.

After the first connection, a program no longer ends by itself when the reader
of its output goes away, as in `program | head -1`: it ignores `SIGPIPE`, so
that a peer that leaves is an `Err` and not the end of the program.

`NetError` is a record with `code` and `message`. The codes are
`invalid_argument`, `dns_failed`, `connection_refused`, `connection_reset`,
`network_unreachable`, `timed_out`, `closed`, `backpressure`, and
`net_failure`. When `async main` returns one, the program prints
`net error [code]: message` to stderr and exits with status 1. There are no
timeouts yet. A wait can be stopped with `cancel`, but a lookup that already
runs keeps a background thread busy, and the program exits only when that
thread is done.

## Names and blocking calls

`Task` and `spawn`/`cancel` are not keywords; `async`/`await` are. `input()`
carries the compiler-owned `Blocking` effect, propagated through helpers and
callables, and is rejected in async functions even when called indirectly;
await `io.read_line()` there. The calls of `std.fs` are rejected the same way;
await `io.read_file()` and `io.write_file()` instead.
`print()` stays synchronous and may block. See
[`21a-async-tasks.sl`](../../examples/04-expert/21a-async-tasks.sl) and, for
I/O with `std.io`,
[`21-async-await.sl`](../../examples/04-expert/21-async-await.sl). Synchronous
`yield` belongs to [SEP-041](../../proposals/041-generators-and-yield.md).

[Previous: Effects](01-effects.md) | [Expert](README.md) | Next: [Regions](03-regions.md)

Designed in: [SEP-023: Async and Await](../../proposals/023-async-await.md), [SEP-040: Concurrent Executor and Async I/O](../../proposals/040-concurrent-executor-and-async-io.md).
