---
sep: 064
status: implemented
proposed: 2026-12-24
approved: 2026-12-24
implemented: 2026-12-24
superseded-by:
categories: [networking, concurrency]
depends-on: [040, 061]
related: [068, 072, 082]
---

# TCP Servers

> **Status:** implemented on Linux. Answers #202. It adds to `std.network.net` of
> [SEP-040](040-concurrent-executor-and-async-io.md), which leaves servers out.

**Guide:** [`std.network.net`](../lang/std/network/net.md#servers). **Example:** [`21g-tcp-server.sl`](../examples/04-expert/21g-tcp-server.sl).

## Motivation

`std.network.net` calls servers and cannot be one. A small service, a test with a fake server, and
the HTTP server that may come later all need the same three things: wait at a port, take a
connection, and stop.

## Proposal

```sigil
import std.network.net as net
from std.network.net import NetError, TcpStream

async fn echo(client: TcpStream) -> Result[None, NetError]:
    loop:
        let data = try await net.read(client, 4096)
        if data is None:
            break
        try await net.write(client, data ?? [])
    return await net.close(client)

async fn main() -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', 8080)
    loop:
        let client = try await net.accept(server)
        let _ = spawn(echo(client))
```

| Function | Result |
|---|---|
| `listen(host: string, port: int32, shared: bool = false)` | `Task[Result[TcpListener, NetError]]` |
| `accept(listener: TcpListener)` | `Task[Result[TcpStream, NetError]]` |
| `port(listener: TcpListener)` | `int32` |
| `stop(listener: TcpListener)` | `None`, at once |
| `peer(stream: TcpStream)` | `Address`, a record with `host: string` and `port: int32` |

These five functions are the whole API. `accept` gives the `TcpStream` that `connect` gives,
so `read`, `write`, and `close` work on it unchanged. `TcpListener` is an opaque handle like
it: no fields, no `==`, no text.

### `listen`

- The host is required, because it decides who can connect: `'127.0.0.1'` is this machine
  only, `'0.0.0.0'` is every IPv4 network, and `'::'` is every network, IPv4 included. A name
  such as `'localhost'` is looked up, and its first address is used.
- Port 0 lets the system choose a free port, and `port(listener)` tells which. Tests need
  this.
- When it returns, clients can connect. The system keeps up to 128 that nobody has accepted
  yet; more have to wait or are refused.
- The port is free again as soon as the program ends, also when old connections are still
  winding down (`SO_REUSEADDR`). Two listeners cannot have the same port, unless both say `shared=true`.

Two reasons are new in `NetReason` ([SEP-061](061-errors-of-the-standard-library.md)):

| Variant | Cause |
|---|---|
| `AddressInUse` | another listener has the port |
| `PermissionDenied` | a port under 1024 without the right to use it |

### `accept`

- Several Tasks can wait in `accept`. They get the clients in the order in which they asked,
  and as many as wait get one in the same turn of the event loop. A server that is busy needs several:
  with one, each new client waits for a whole round of the others.
- Cancelling a Task that waits loses no client: the next `accept` gets it. This holds too when
  the client is there already and the Task has not run since.
- A client that dropped the connection before it was accepted is skipped, not an error. One that
  only finished what it had to say still counts: it may wait for an answer.
- With too many open files, the clients in the queue are closed, so that they do not wait for
  ever, and `accept` gives an `Err` with the errno (`EMFILE`). A server can go on: the next
  `accept` waits again.

### `stop`

- No client connects after it, and each `accept` that waits ends with `Closed`. Clients that
  are accepted already go on.
- It waits for nothing, so it is no Task. A second `stop` does nothing. It ends a `linear` or
  `affine` variable ([SEP-025](025-linear-types.md)), as `close` does for a stream.
- When the last reference to the listener goes away, it stops by itself. A Task that waits in
  `accept` is such a reference.

It is not called `close`, because a function of `std` has one signature, and `close(stream)`
is a Task with a result.

### `peer`

- It gives the address of the other end, for a stream of `accept` or of `connect`. A server needs it
  for its log and for a limit for each client.
- The stream remembers it, so it is no `Result`, and the answer is the same after the connection has
  ended.
- An IPv4 client of a listener at `'::'` has its IPv4 address, and not `::ffff:127.0.0.1`.

## Many clients

| The load | The answer |
|---|---|
| many clients that mostly wait for the network | Tasks, in one thread |
| more clients than one core can serve | one worker for each core, with `shared=true` |
| much computing for some clients | Tasks for the sockets, workers for the computing |
| separate programs, or a new version beside the old one | processes, with `shared=true` |

A worker is a thread of the system ([SEP-045](045-workers-and-isolates.md)). A program can
start with the first row and move down without a change to `serve`.

**With Tasks.** One Task for each client, as above, is enough while they mostly wait. To set a
limit, start a fixed number of Tasks that accept:

```sigil
async fn answer(client: TcpStream) -> None:
    match await echo(client):
        Err(error) => print(error.message)
        _ => print('served')

async fn serve(server: TcpListener) -> None:
    loop:
        match await net.accept(server):
            Ok(client) => await answer(client)
            Err(error) => print(error.message)

async fn main() -> Result[None, NetError]:
    let server = try await net.listen('0.0.0.0', 8080)
    for _ in 0..100:
        let _ = spawn(serve(server))
    return Ok(None)
```

At most 100 clients are served at once, and the others wait in the queue of the system. `main`
waits for the Tasks that it spawned. Note that `serve` handles the errors itself: a `try` in
the loop would end the server when one client fails. A server that is stopped needs a way out
of that loop, because `accept` gives `Closed` each time after a `stop`.

**With workers.** One Task that computes stops all the others of its thread, and one thread uses
one core. With `shared=true`, each worker listens at the same port for itself:

```sigil
async fn work(port: int32) -> Result[None, NetError]:
    let server = try await net.listen('0.0.0.0', port, shared=true)
    for _ in 0..100:
        let _ = spawn(serve(server))
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    for _ in 1..worker.cpu_count():
        let _ = try worker.spawn(work, 8080)
    print(await work(8080))
    return Ok(None)
```

The system shares the new clients out (`SO_REUSEPORT`), and each worker serves its own with
Tasks. Every listener of the port has to say `shared=true`, and has to belong to the same user;
otherwise `listen` gives `AddressInUse`. Without `shared` a second listener is always an error,
so nobody takes a port by accident.

A `TcpListener` and a `TcpStream` belong to one worker and do not go to another. When only some
clients need much computing, or all of them need one common state, the sockets stay in one worker,
and it sends the work to the others through a channel.

**With processes.** The same `shared=true` works between programs of one user. A crash of one does
not touch the others, and a new version can start before the old one stops. They share no memory.

## Time limits

No function of `std.network.net` has a limit of its own. `time.timeout` ([SEP-068](068-time-limits.md))
gives one to any Task, and a server on the open network needs it for every client:

```sigil
let read = try await time.timeout(net.read(client, 4096), time.seconds(10))
```

## Implementation notes

- `src/runtime/std/network/listener.c` makes the socket itself and only asks libuv whether a client waits
  (`uv_poll_t`). It takes a client from the system when a Task wants it, so clients wait in the
  queue of the system and not in memory. `uv_listen` takes one before anyone calls `accept`, and
  with no free descriptor it closes the queue and tells nobody, so `accept` could not give an `Err`.
- Each listener keeps one spare descriptor. When no other is free, it gives that one up to take
  the clients in the queue and close them. `listen` fails when it cannot open the spare.
- The Task of an `accept` can finish and its awaiter can be cancelled before it runs. The executor
  remembers whether an `await` gave a result out (`sigil_task_was_received`). A client that nobody
  received goes back to the listener.
- Streams come from `streams/` and do not change. `net.c` looks up the host.
- When a listener stops, the system drops the clients in its queue, also with `shared`: they do not
  go to the other listeners of the port.
- Tests on the loopback device, with port 0: an echo, 200 clients at once, a busy port,
  cancel and `stop` with Tasks that wait, a client that leaves early, no free descriptors,
  IPv6 when the machine has it, `shared` with two workers and with two processes, and all of
  it under ASan. With a server in the language, `std.network.net` gets its first example program.

## Alternatives considered

- **A callback for each client**, `net.serve(host, port, handler)`, as in `asyncio`. It hides the
  loop, and then needs options for the limit, errors, and the end. It is five lines on top of
  `accept`.
- **`listen` without a host.** Shorter, and either open to the whole network by surprise or
  closed by surprise.
- **Sending a `TcpStream` to a worker.** The descriptor could move, but reads that wait and
  bytes that are buffered belong to the old loop. `shared` needs none of it.
- **`accept` as an iterator** for `for client in server`. There is no async iteration.

## Decisions

| Question | Decision |
|---|---|
| `stop(listener)`, or `close_listener`? | `stop` |
| Is `listen` a Task? | yes: it can look up a name, and everything that can fail in `std.network.net` is awaited |

## Not included

- TLS ([SEP-072](072-tls.md)), HTTP (#207), UDP, and Unix sockets.
- Options such as `TCP_NODELAY` and the length of the queue.
- Stopping at a signal such as `SIGTERM`. [SEP-069](069-stopping-a-service.md) later added the wait for
  `SIGINT` and `SIGTERM`, and [SEP-082](082-http.md#the-server) uses it in the HTTP server.
- Windows and macOS.

## See also

- [SEP-023: Async and Await](023-async-await.md)
- [SEP-040: Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)

## Revision history

### Update — 2026-12-28

- Linked TCP to the executor and standard errors. Added navigation to deadlines, TLS
  and HTTP.

### Update — 2026-12-30

- Linked the signal support that shipped later.
