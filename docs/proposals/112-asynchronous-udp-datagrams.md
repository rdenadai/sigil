---
sep: 112
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [networking, concurrency]
depends-on: [040, 064, 068, 094]
related: [061, 082]
---

# Synchronous and Asynchronous UDP Datagrams

> **Status:** accepted. Answers [#741](https://git.rdenadai.dev/rdenadai/sigil/issues/741).

## Motivation

[SEP-064](064-tcp-servers.md) covers TCP streams over the asynchronous
executor. UDP applications exchange individually framed datagrams. Reading
from them needs distinct rules for an empty message, packet boundaries,
truncation and missing traffic.

A discovery client may broadcast a query and receive several unrelated
replies. A telemetry sender may use only one destination for its lifetime.
Both need explicit message boundaries, time limits and predictable memory
under load. The same operations should work in a blocking command-line tool.

## Proposed interfaces

Import `std.network.udp` for Tasks or `std.network.udp_sync` for blocking
calls, following the split in [SEP-082](082-http.md). Both use
`net.Address { host: string, port: int32 }` and `net.NetError`. A
`Datagram` owns `peer: net.Address` and `data: list[byte]`. Each module
has its own opaque `Socket`. Never pass a socket between the two.

In the table, `T` means the success type. Async operations return
`Task[Result[T, net.NetError]]`. Blocking operations return
`Result[T, net.NetError]` and carry the `Blocking` effect.
`local_address` is an immediate `Result` on both handles.

| Operation | T | Behavior |
|---|---|---|
| `bind(endpoint: net.Address, options: Options = Options())` | `Socket` | Bind one local endpoint. Port zero requests an ephemeral port. |
| `connect(peer: net.Address, options: Options = Options())` | `Socket` | Create a connected socket with a system-selected local address. |
| `local_address(socket: Socket)` | `net.Address` | Return the actual bound endpoint. |
| `send_to(socket: Socket, peer: net.Address, data: list[byte])` | `None` | Submit one packet on an unconnected socket. |
| `recv_from(socket: Socket, limit: int64 = 65535)` | `Datagram` | Receive a packet and its source. |
| `send(socket: Socket, data: list[byte])` | `None` | Submit one packet to a connected peer. |
| `recv(socket: Socket, limit: int64 = 65535)` | `list[byte]` | Receive from the connected peer only. |
| `join(socket: Socket, group: string, interface: string = '')` | `None` | Join a multicast group on an unconnected socket. |
| `leave(socket: Socket, group: string, interface: string = '')` | `None` | Drop that exact membership. |
| `close(socket: Socket)` | `None` | Release memberships and the endpoint. Repeated closes succeed. |

`Options` accepts named constructor arguments. `broadcast: bool = false`
enables IPv4 broadcast sends. `receive_buffer: int64 = 0` and
`send_buffer: int64 = 0` request kernel buffer sizes in bytes. Zero keeps
the system default. Positive requests can be rounded by the kernel.
Each module owns its own options type. Validate settings before binding.
Configuration failures close any partially initialized handle.

### Deadlines

Only `udp_sync.Options` accepts `timeout: Option[Duration] = None`.
A positive duration bounds each blocking send or receive independently.
An absent timeout permits an indefinite wait. Reject a nonpositive
duration with `InvalidArgument`. Expiration returns `NetReason.TimedOut`.
Use one monotonic deadline across retries.

For async calls use [SEP-068](068-time-limits.md) `time.timeout`.
For example, a bounded receive returns
`Result[Result[Datagram, net.NetError], TimeoutError]` after awaiting.
The outer error identifies the caller's deadline and the inner error
identifies a transport failure. Neither deadline closes the socket.
Once submitted, a packet may still arrive after a timeout in either mode.

## Complete examples

The loopback example lets the OS choose a port, sends an empty message and
receives it without an external service. Final handle release also closes
resources on an early return.

```sigil
import std.network.net as net
import std.network.udp as udp
import std.chrono.time as time

async fn main() -> Result[None, Error]:
    let endpoint = net.Address { host: '127.0.0.1', port: 0 }
    let server = try await udp.bind(endpoint)
    let client = try await udp.connect(try udp.local_address(server))
    let empty: list[byte] = []
    try await udp.send(client, empty)
    let received = try await time.timeout(udp.recv_from(server, limit=128), time.seconds(1))
    let packet = try received
    print(packet.data.len())  # 0
    try await udp.close(client)
    return await udp.close(server)
```

The blocking client sets a per-operation timeout when opening its socket.
This sender submits a single discovery message.

```sigil
import std.network.udp_sync as udp
import std.chrono.time as time
import std.network.net as net

fn main() -> Result[None, Error]:
    try broadcast_query()
    return Ok(None)

fn broadcast_query() -> Result[None, net.NetError]:
    let endpoint = net.Address { host: '0.0.0.0', port: 0 }
    let target = net.Address { host: '255.255.255.255', port: 7000 }
    let options = udp.Options(broadcast=true, timeout=Some(time.seconds(1)))
    let socket = try udp.bind(endpoint, options)
    let query: list[byte] = [byte(1)]
    try udp.send_to(socket, target, query)
    return udp.close(socket)
```

## Semantics and errors

- Require literal IPv4 or IPv6 addresses, same-family peers and ports
  1 through 65535 for destinations. Reuse the validation rules of
  [proposed SEP-104](https://git.rdenadai.dev/rdenadai/sigil/pulls/749).
  Bind IPv6 separately. A connected peer filters traffic without a handshake
  or a guarantee of delivery, ordering or identity.
- Require receive limits in 1 through 65535 and reject payloads above
  65535 bytes before allocating. Actual platform and protocol limits can
  be lower. Consume a truncated packet and return an error without a prefix.
  Never split a send or concatenate receives.
- Join by literal multicast address and local interface address of the same
  family. Empty interface selects the system default. Reject duplicate joins,
  absent memberships, invalid modes and negative buffer sizes as
  `InvalidArgument`. Sending to a multicast address requires no subscription.
- Permit one pending receive and one pending send per socket. Return
  existing `Backpressure` on a competing call. Snapshot send data before
  submission. The OS can drop traffic while no receive is pending.
- Extend `NetReason` with `Truncated` and `MessageTooLarge` for receive
  truncation and excessive send size. Audit existing exhaustive matches
  and document the required migration before release. Reuse `TimedOut`,
  `Closed`, `PermissionDenied` and the other existing transport reasons.

## Implementation notes

Keep validation and mode checks in Sigil. Use the existing
[libuv UDP callbacks](https://docs.libuv.org/en/v1.x/udp.html) on the
owning executor. Zero bytes with a sender means an empty message. Zero
bytes without a sender produce no user event. Check `UV_UDP_PARTIAL`
before delivering. The blocking adapter uses platform socket calls and
monotonic deadlines with the same validation and error mapping. It never
drives a nested executor. Require libuv only on paths that need it under
[SEP-094](094-native-dependencies.md).

Serialize async readiness, cancellation and close on the owning executor.
Leave deadline arbitration to `time.timeout`. Cancelling an outstanding
receive removes its waiter before another receive can take the slot.
Task cancellation follows [SEP-068](068-time-limits.md) and never closes
the socket implicitly. A submitted send may still arrive. Hold the send slot
and its bytes until native completion. Close settles pending callers with
`Closed`, discards late callbacks and releases the native handle exactly once.

## Decisions and alternatives considered

Support both interfaces, both families, connected and unconnected sockets,
broadcast, multicast, buffer sizing and timeouts. Separate imports make
blocking calls visible. A stream facade loses the boundary of an empty
packet. An unbounded application queue hides overload and consumes memory.
Leave dual-stack binding, port sharing and reliable delivery outside this API.

## Performance and validation

Expect O(payload) copying and O(receive limit + active send bytes + membership
count) storage per socket outside kernel buffers. Compare sync and async
loopback with native baselines at 0, 64, 1200 and 8192 bytes. Report latency
percentiles, loss, throughput, CPU, peak RSS and outstanding allocations
under saturation. Count successful receives independently of sends.

Test IPv4 and IPv6, exact limits and one byte over, competing callers, peer
filtering, timeouts, cancellation races and port release. Use controlled
network interfaces for broadcast and multicast tests. Inject unsupported
options, late callbacks and failed joins. Reject `udp.Options(timeout=...)`
in analysis. Test that a caller deadline, a transport error before the
deadline and a blocking timeout yield their respective error types. Reuse
the socket after each timeout. Check both modes under sanitizers.

## Revision history

### Update — 2026-12-28

- Expanded UDP to include blocking and asynchronous sockets, connected peers,
  multicast and broadcast.
- Kept timeout options on blocking sockets only. Asynchronous callers use SEP-068 to
  distinguish deadlines from transport errors.
- Indexed the proposal under `networking`, `concurrency` and recorded prerequisites
  for implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Recorded design approval for [PR #751](https://git.rdenadai.dev/rdenadai/sigil/pulls/751).
  Implementation and validation are pending.
