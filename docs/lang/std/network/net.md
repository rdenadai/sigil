# `std.network.net`: TCP Clients and Servers

**Status: implemented.** Linux is tested, macOS is best effort, and Windows is
not supported yet.

`std.network.net` looks up names, talks to TCP servers and can be one, from async code. The
[Async page](../../04-expert/02-async.md#talking-to-a-server-with-stdnetworknet) has a
complete HTTP request.

```sigil
import std.network.net as net
from std.network.net import NetError

async fn main() -> Result[None, NetError]:
    print(try await net.resolve('127.0.0.1'))
    match await net.connect('127.0.0.1', 0):
        Ok(_) => print('connected')
        Err(error) => print(error.reason)
    return Ok(None)
```

This prints `[127.0.0.1]` and `InvalidArgument`, because the port of a
server starts at 1. More programs:
[`21g-tcp-server.sl`](../../../examples/04-expert/21g-tcp-server.sl).

## Functions

```text
async fn resolve(host: string) -> Result[list[string], NetError]
async fn connect(host: string, port: int32, tls: bool = false, trust: string = '') -> Result[TcpStream, NetError]
async fn read(stream: TcpStream, count: int32) -> Result[Option[list[byte]], NetError]
async fn read_exact(stream: TcpStream, count: int64) -> Result[list[byte], NetError]
async fn write(stream: TcpStream, data: list[byte]) -> Result[None, NetError]
async fn close(stream: TcpStream) -> Result[None, NetError]
async fn listen(host: string, port: int32, shared: bool = false, certificate: string = '', key: string = '') -> Result[TcpListener, NetError]
async fn accept(listener: TcpListener) -> Result[TcpStream, NetError]
fn port(listener: TcpListener) -> int32
fn stop(listener: TcpListener) -> None
fn peer(stream: TcpStream) -> Address
```

### `resolve`

Gives the addresses of a name.

### `connect`

A name can have several addresses. An address that does not answer in 250 ms, or
that refuses, does not hold the next one, and the first connection wins. When all
fail, `connect` gives the first refusal. If no address answers, that can take
minutes. [`time.timeout`](../chrono/time.md#time-limits-timeout) sets a limit, and gives up the connection:

```sigil
async fn call(host: string, port: int32) -> Result[TcpStream, Error]:
    let found = try await time.timeout(net.connect(host, port), time.seconds(5))
    return Ok(try found)
```

### `read`

Gives 1 to `count` bytes as soon as some arrive, or `None` when the peer has
finished. One read is not one message: TCP keeps the order of the bytes, not the
borders between writes. A read of 0 bytes returns an empty list at once, or
`None` after the end.

### `read_exact`

Waits until all of `count` bytes are there, for a protocol that says how long its parts are:

```sigil
let head = binary.Reader(try await net.read_exact(stream, 4))
let body = try await net.read_exact(stream, try head.uint(bytes=4))
```

When the peer finishes before, it is `Closed`. The bytes that came are gone, also when the
call is cancelled. A count from the peer takes no memory before its bytes arrive, but a peer
can send that many: check it against a limit. [`std.formats.binary`](../formats/binary.md) has the `Reader`.

### `write`

Copies the list when it is spawned or awaited, so you can change the list right
after `spawn(net.write(...))`. `Ok` means that the system has taken every byte,
not that the peer read them.

When too many earlier writes still wait, `write` returns `Backpressure` and sends
nothing: await the earlier ones, then try again.

### `peer`

Tells who is at the other end, for a log or a limit for each client:

```sigil
let address = net.peer(client)
print(`{address.host} port {address.port}`)   # 203.0.113.7 port 50412
```

`Address` is a record with `host: string` and `port: int32`. The answer stays the same
after the connection has ended. `host` is always a number and never a name. Behind a
proxy, it is the address of the proxy.

### `close`

Waits for the writes before it. If it matters that the peer gets them, read until
`None` first: closing with unread input makes the system drop the connection, and
with it what it had not sent yet. Cancelling a pending `close` closes the
connection at once. Another `close` returns the result of the first. With
[TLS](#tls), a client that never read waits up to a second for the server to end
too. `close` ends a [`linear` or `affine`](../../04-expert/13-linear-and-affine.md)
variable.

Reads of a stream are served in order, and so are its writes. A read and a write
can wait at the same time.

## Servers

```sigil
import std.network.net as net
from std.network.net import NetError, TcpListener, TcpStream

async fn echo(client: TcpStream) -> Result[None, NetError]:
    loop:
        let data = try await net.read(client, 4096)
        if data is None:
            break
        try await net.write(client, data)
    return await net.close(client)

async fn serve(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(echo(try await net.accept(server)))

async fn main() -> Result[None, NetError]:
    return await serve(try await net.listen('127.0.0.1', 8080))
```

A client that fails ends only its own Task here. `serve` ends when `accept` fails:
after `stop`, or when the program has too many open files.

### `listen`

Opens a port. When it returns, clients can connect: up to 128 wait in the system
until `accept` takes them.

- `host` decides who can connect: `'127.0.0.1'` is this machine only, `'0.0.0.0'`
  is every IPv4 network, and `'::'` is every network, IPv4 included. A name is
  looked up, and its first address is used.
- Port 0 lets the system choose a free port. `port` tells which.
- A port that another listener has gives `AddressInUse`. It is free again as soon as
  the listener stops or the program ends.

### `accept`

Waits for the next client and gives its `TcpStream`. Tasks that wait together get
the clients in the order in which they asked, so a fixed number of Tasks that accept
and answer is a limit on the clients that are served at once.

As many Tasks as wait get a client in the same turn of the event loop. With only one Task that
accepts, a program with hundreds of busy clients lets a new one wait for a whole round of the
others. [`std.network.http`](http.md) accepts with 16.

A cancelled `accept` loses no client: the next `accept` gets it. This holds for the
Task of `accept` itself: a function of yours that returns the client has its result
dropped like any other, which closes the connection. A client that dropped the
connection while it waited is skipped. When no file can be opened any more, the clients
that wait are closed, and `accept` gives `Other` with the number of `EMFILE`; the next
one waits again.

### `stop`

Closes the port at once. Each `accept` that waits ends with `Closed`, and so does
every later one. Clients that wait in the system are dropped, and clients that are
accepted already go on. A second `stop` does nothing. `stop` ends a
[`linear` or `affine`](../../04-expert/13-linear-and-affine.md) variable.

### Several workers or programs

One [worker](../../04-expert/16-workers.md) uses one processor. With `shared=true`,
each worker listens at the same port for itself, and the system divides the clients:

```sigil
async fn work(port: int32) -> Result[None, NetError]:
    return await serve(try await net.listen('0.0.0.0', port, shared=true))

async fn main() -> Result[None, WorkerError]:
    for _ in 1..worker.cpu_count():
        let _ = try worker.spawn(work, 8080)
    print(await work(8080))
    return Ok(None)
```

Several programs of one user can share a port in the same way. Every listener of the
port needs `shared=true`; otherwise `listen` gives `AddressInUse`. When a listener
stops, the clients that wait for it are dropped and do not go to the others.

## TLS

Most services on the internet take only encrypted connections. A client says `tls=true`:

```sigil
let server = try await net.connect('example.com', 443, tls=true)
```

The result is a `TcpStream` like any other: `read`, `write` and `close` work as before.
`connect` returns after it has checked who answers. The certificate of the server must come
from somebody that the system trusts, be valid today, and name the host that you asked for.
The check cannot be turned off.

A server of your own has a certificate that the system does not know. Name it, or the one of
its authority, in a PEM file. Only the certificates of this file count then:

```sigil
let server = try await net.connect('localhost', 8443, tls=true, trust='ca.pem')
```

A server gives the file with its certificate, followed by those that sign it, and the file
with its key:

```sigil
let server = try await net.listen('0.0.0.0', 443, certificate='cert.pem', key='key.pem')
```

[`21l-tls.sl`](../../../examples/04-expert/21l-tls.sl) makes a certificate for a test and uses it on
both sides.

- `accept` does not wait for the greeting of TLS. The first `read` or `write` of a client does
  it, so a client that fails gives the error to its own Task. Set a
  [time limit](../chrono/time.md#time-limits-timeout) there: a client can stay silent.
- `listen` reads the files once. For a new certificate, open a second listener with
  `shared=true`, and stop the first one.
- A connection that ends without the goodbye of TLS gives `TlsFailed` from `read` and not
  `None`: somebody may have cut it, and data may be missing. `close` says goodbye. A stream that
  is only dropped does not.
- After a `TlsFailed`, every later `read` and `write` of the connection gives it again.
- The versions are TLS 1.2 and 1.3. The certificates of the system come from OpenSSL, and
  the variables `SSL_CERT_FILE` and `SSL_CERT_DIR` replace them. Lists of revoked certificates
  are not used.

Such a program needs OpenSSL 3 to build and to run. A program that names none of these
parameters does not, unless it uses `net.connect` or `net.listen` as a value.

## `TcpStream` and `TcpListener`

Opaque types: no constructor, no fields, no `==`, and no printed form. They
cannot be map keys or set elements. You can store them in variables, fields, and
collections, capture them, and pass them around, but not send them to another
worker. Every copy names the same connection or listener.

When the last copy of a `TcpListener` goes away, it stops by itself. A Task that
waits in `accept` has a copy.

When the last copy of a `TcpStream` goes away, the connection closes by itself. A
Task of `read`, `write`, or `close` has a copy until it ends, so a spawned `read`
keeps the connection open while it waits: cancel it to stop it. Call `close` when
you want to know that your writes were sent.

## Errors

`NetError` is a record with `reason: NetReason` and `message: string`:

| Reason | Meaning |
|---|---|
| `InvalidArgument` | a NUL character, a port outside 1 to 65535 (0 to 65535 for `listen`), a negative count, `trust` without `tls`, or only one of `certificate` and `key` |
| `DnsFailed` | the name has no address |
| `ConnectionRefused` | nothing listens there |
| `ConnectionReset` | the peer dropped the connection |
| `NetworkUnreachable` | there is no route to the host |
| `TimedOut` | the system gave up |
| `Closed` | the stream was closed or the listener stopped before |
| `Backpressure` | too many writes still wait |
| `AddressInUse` | another listener has the port |
| `PermissionDenied` | the system refused, such as a port under 1024 without the right to use it |
| `TlsFailed` | TLS did not accept the other side, a file, or the way the connection ended; the message says why |
| `Other { errno: int32 }` | any other failure, with the number that the system gives it, or 0 |

## Limits

- A wait can be stopped with `cancel`. A lookup that already runs keeps a
  background thread busy, and the program exits only when that thread is done.
- A client that stays silent is not closed by itself. A server on an open network needs
  a [time limit](../chrono/time.md#time-limits-timeout) for every client:
  `time.timeout(net.read(client, 4096), time.seconds(10))`.
- After the first connection, a program ignores `SIGPIPE`, so that a peer that
  leaves is an `Err` and not the end of the program. It also no longer ends by
  itself when the reader of its output goes away, as in `program | head -1`.

[Standard library](../README.md)

Designed in: [SEP-040: Concurrent Executor and Async I/O](../../../proposals/040-concurrent-executor-and-async-io.md), [SEP-064: TCP Servers](../../../proposals/064-tcp-servers.md), [SEP-072: TLS](../../../proposals/072-tls.md), [SEP-085: Binary Data](../../../proposals/085-binary-data.md).
