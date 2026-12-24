# `std.net`: TCP Clients

**Status: implemented.** Linux is tested, macOS is best effort, and Windows is
not supported yet. There are no TCP servers and no timeouts yet.

`std.net` looks up names and talks to TCP servers from async code. The
[Async page](../04-expert/02-async.md#talking-to-a-server-with-stdnet) has a
complete HTTP request.

```sigil
import std.net as net
from std.net import NetError

async fn main() -> Result[None, NetError]:
    print(try await net.resolve('127.0.0.1'))
    match await net.connect('127.0.0.1', 0):
        Ok(_) => print('connected')
        Err(error) => print(error.reason)
    return Ok(None)
```

This prints `[127.0.0.1]` and `InvalidArgument`, because a port starts at 1. No
example program uses `std.net`: one would need a server.

## Functions

```text
async fn resolve(host: string) -> Result[list[string], NetError]
async fn connect(host: string, port: int32) -> Result[TcpStream, NetError]
async fn read(stream: TcpStream, count: int32) -> Result[Option[list[byte]], NetError]
async fn write(stream: TcpStream, data: list[byte]) -> Result[None, NetError]
async fn close(stream: TcpStream) -> Result[None, NetError]
```

### `resolve`

Gives the addresses of a name.

### `read`

Gives 1 to `count` bytes as soon as some arrive, or `None` when the peer has
finished. One read is not one message: TCP keeps the order of the bytes, not the
borders between writes. A read of 0 bytes returns an empty list at once, or
`None` after the end.

### `write`

Copies the list when it is spawned or awaited, so you can change the list right
after `spawn(net.write(...))`. `Ok` means that the system has taken every byte,
not that the peer read them.

When too many earlier writes still wait, `write` returns `Backpressure` and sends
nothing: await the earlier ones, then try again.

### `close`

Waits for the writes before it. If it matters that the peer gets them, read until
`None` first: closing with unread input makes the system drop the connection, and
with it what it had not sent yet. Cancelling a pending `close` closes the
connection at once. Another `close` returns the result of the first. It ends a
[`linear` or `affine`](../04-expert/13-linear-and-affine.md) variable.

Reads of a stream are served in order, and so are its writes. A read and a write
can wait at the same time.

## `TcpStream`

An opaque type: no constructor, no fields, no `==`, and no printed form. It
cannot be a map key or a set element. You can store it in variables, fields, and
collections, capture it, and pass it around; every copy names the same
connection.

When the last copy goes away, the connection closes by itself: pending reads end
with `Closed`, and unfinished writes are cancelled. Call `close` when your writes
have to be sent.

## Errors

`NetError` is a record with `reason: NetReason` and `message: string`:

| Reason | Meaning |
|---|---|
| `InvalidArgument` | a NUL character, a port outside 1 to 65535, or a negative count |
| `DnsFailed` | the name has no address |
| `ConnectionRefused` | nothing listens there |
| `ConnectionReset` | the peer dropped the connection |
| `NetworkUnreachable` | there is no route to the host |
| `TimedOut` | the system gave up |
| `Closed` | the stream was closed before |
| `Backpressure` | too many writes still wait |
| `Other { errno: int32 }` | any other failure, with the number that the system gives it, or 0 |

## Limits

- A wait can be stopped with `cancel`. A lookup that already runs keeps a
  background thread busy, and the program exits only when that thread is done.
- After the first connection, a program ignores `SIGPIPE`, so that a peer that
  leaves is an `Err` and not the end of the program. It also no longer ends by
  itself when the reader of its output goes away, as in `program | head -1`.

[Standard library](README.md)

Designed in: [SEP-040: Concurrent Executor and Async I/O](../../proposals/040-concurrent-executor-and-async-io.md).
