# Async and Await

**Status: implemented.** [SEP-023](../../proposals/023-async-await.md)
defines the language design. Async programs compile and run on a
single-threaded Task executor; Linux is the supported platform. `std.files.io` offers
timers, line input and whole-file reads and writes, `std.network.net` offers DNS lookups,
TCP clients and servers, and `std.system.process` runs child processes. macOS CI and
Windows come later; see
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md).

Calling an `async fn` runs nothing. It returns a `Task[T]`, whose body starts when
you `await` the Task or pass it to `spawn`:

```sigil
async fn square(value: int32) -> int32:
    return value * value

async fn main() -> None:
    let first = spawn(square(3))
    print(await square(2))
    print(await first)
```

This prints `4` and `9`.

- `await` gives the result, and lets other Tasks run until it is there. It binds
  like `try`, so write `(await task) + 1` to await only `task`.
- `spawn` starts a Task that runs beside the current one. One thread runs all
  Tasks, so they take turns; each turn ends at an `await` that has to wait. See
  [where a turn ends](19-memory-safety.md#tasks-take-turns).
- `await` and `spawn` work only inside an `async fn`. `await` is also rejected in
  `finally` and inside a `handle` expression.

A call whose Task you drop is error `E0309`, because its body would never run.
Await it, spawn it, or write `let _ = square(4)`.

When every Task waits and none can wake, the program aborts with
`deadlock: all tasks are waiting`.

## Cancel a Task

`cancel(task)` works anywhere. The Task stops at its next `await` and runs its due
`finally` blocks. A call that it awaits directly, such as `await work()`, is
cancelled with it, and the `finally` blocks of the Task run before those of the
call. A spawned Task, or one that something else still holds, keeps running, so
spawn work that must finish.

[`time.timeout(task, limit)`](../std/chrono/time.md#time-limits-timeout) cancels a Task that
takes too long, and gives an `Err` to the one that waits.

## Groups of Tasks

A Task that is cancelled, or that has ended, leaves the Tasks that it spawned behind: they run
until they end. [`tasks.group(work)`](../std/concurrent/tasks.md) keeps them together:

```sigil
import std.concurrent.tasks as tasks

async fn page(user: int64) -> Result[string, Error]:
    let profile = spawn(load_profile(user))
    let rights = spawn(load_rights(user))
    let name = try await profile        # Err: `rights` is cancelled
    let level = try await rights
    return Ok(`{name}: {level}`)

async fn answer(user: int64) -> Result[string, Error]:
    return await tasks.group(page(user))
```

The group waits for all the Tasks that `page` starts, and for those that they start. When
`page` gives an `Err`, or something cancels the group, the others are cancelled.

## Tasks and errors

A Task that can fail is a `Task[Result[T, E]]`, and `try await` unwraps it. An
`Err` of a spawned Task that nobody awaits goes unseen: `async main` waits for the
Task to end, but does not fail. So `spawn(work())` without a name is error `E0437` when
`work` can fail: keep the Task and await it, or write `let _ = spawn(work())`.

## Tasks as values

`async fn f() -> T` has the same type as `fn f() -> Task[T]`, so either form can
override a method, satisfy a protocol, or be passed as the other. There are no
async lambdas.

You can store and capture a Task, but not compare or print it, or use it as a map
key or set element. A record that holds a Task cannot become a protocol or row
value, since those compare and hash the record.

Async functions and Task types cannot declare effects; handle effects inside the
async body. A `handle` waits for the Tasks spawned inside it before it returns, as a
[group](#groups-of-tasks) does.

## Waiting with `std.files.io`

```sigil
import std.files.io as io
import std.chrono.time as time
from std.files.io import IoError

async fn countdown(name: string, wait: time.Duration) -> None:
    await time.sleep(wait)
    print(`{name} is ready`)

async fn main() -> Result[None, IoError]:
    let tea = spawn(countdown('tea', time.milliseconds(300)))
    let toast = spawn(countdown('toast', time.milliseconds(200)))
    await tea
    await toast
    let line = (try await io.read_line()) ?? 'nothing'
    print(`you typed {line}`)
    return Ok(None)
```

Both countdowns wait at once, so the program takes 300 ms, not 500.
[`time.sleep`](../std/chrono/time.md#waiting) cannot fail, so it needs no `try`.

| Call | Result when awaited |
|---|---|
| `time.sleep(duration)` | `None` |
| `io.read_line()` | `Result[Option[string], IoError]`, with `None` at the end of the input |
| `io.read_text(path)`, `io.read_bytes(path)` | `Result[string, IoError]` or `Result[list[byte], IoError]`, the whole file |
| `io.write_text(path, text)`, `io.write_bytes(path, data)` | `Result[None, IoError]`; creates the file or replaces its content |

`cancel` stops any of these waits. Use either `input()` or `io.read_line()` in a
program, not both: each keeps bytes the other cannot see. See
[Reading standard input](../02-intermediate/08-files.md#reading-standard-input).

[`21c-async-files.sl`](../../examples/04-expert/21c-async-files.sl) reads and
writes files. [`std.files.io`](../std/files/io.md#async-functions) has the details of each
call, and [`std.formats.encoding`](../std/formats/encoding.md) turns text into bytes and back.

## Talking to a server with `std.network.net`

```sigil
import std.formats.encoding as encoding
import std.network.net as net
from std.network.net import NetError

async fn fetch(host: string, port: int32) -> Result[string, NetError]:
    let stream = try await net.connect(host, port)
    let request = `GET / HTTP/1.0\r\nHost: {host}\r\n\r\n`
    try await net.write(stream, encoding.utf8(request))
    let answer: list[byte] = []
    loop true:
        let data = try await net.read(stream, 4096)
        if data is list[byte]:
            for value in data:
                answer.append(value)
        else:
            break
    try await net.close(stream)
    return Ok(encoding.from_utf8_lossy(answer))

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
between writes, so read until `None` or until you have what you need. An `Ok` from
`write` or `close` means that the system has the bytes, not that the peer read
them.

A `TcpStream` closes by itself when nothing refers to it any more, but its
unfinished writes are lost then. Call `net.close` when they have to be sent.

[`std.network.net`](../std/network/net.md) lists the reasons of its errors and the rules for streams that
several Tasks share. It also has [servers](../std/network/net.md#servers).

## Names and blocking calls

`Task` and `spawn`/`cancel` are not keywords; `async`/`await` are. `input()`
carries the compiler-owned `Blocking` effect, propagated through helpers and
callables, and is rejected in async functions even when called indirectly;
await `io.read_line()` there. The calls of `std.files.fs` are rejected the same way;
await `io.read_text()` and `io.write_text()` instead.
`print()` stays synchronous and may block. Into a pipe or a file its text waits in a buffer, which is written out
when no Task is ready and the program waits. A server reports with
[`std.system.log`](../std/system/log.md#in-a-server), which writes each line at once. See
[`21a-async-tasks.sl`](../../examples/04-expert/21a-async-tasks.sl) and, for
I/O with `std.files.io`,
[`21-async-await.sl`](../../examples/04-expert/21-async-await.sl). Synchronous
`yield` belongs to [SEP-041](../../proposals/041-generators-and-yield.md).

[Previous: Effects](01-effects.md) | [Expert](README.md) | Next: [Iterators](07-iterators.md)

Designed in: [SEP-023: Async and Await](../../proposals/023-async-await.md), [SEP-040: Concurrent Executor and Async I/O](../../proposals/040-concurrent-executor-and-async-io.md), [SEP-064: TCP Servers](../../proposals/064-tcp-servers.md), [SEP-093: Groups of Tasks](../../proposals/093-groups-of-tasks.md).
