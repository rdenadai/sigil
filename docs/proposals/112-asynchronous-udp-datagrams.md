---
sep: 112
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Asynchronous UDP Datagrams

> **Status:** proposed. Answers [#741](https://git.rdenadai.dev/rdenadai/sigil/issues/741).

## Motivation

[SEP-064](064-tcp-servers.md) covers TCP streams over the asynchronous
executor. UDP applications exchange individually framed datagrams. Reading
from them needs distinct rules for an empty message, packet boundaries,
truncation and missing traffic.

## Proposed interfaces

Add `std.network.udp`, with one opaque `Socket` type and `Datagram` records
holding `peer: net.Address` and `data: list[byte]`.

| Candidate function | Behavior |
| --- | --- |
| `udp.bind(local: net.Address) -> Task[Result[Socket, NetError]]` | Bind a literal IPv4 or IPv6 endpoint. A zero port requests an ephemeral port. |
| `udp.local_address(socket: Socket) -> Result[net.Address, NetError]` | Read the bound endpoint, including an assigned port. |
| `udp.send_to(socket: Socket, peer: net.Address, data: list[byte]) -> Task[Result[None, NetError]]` | Submit one datagram to the platform. |
| `udp.recv_from(socket: Socket, limit: int64 = 65535) -> Task[Result[Datagram, NetError]]` | Receive one datagram, bounded by the caller's limit. |
| `udp.close(socket: Socket) -> Task[Result[None, NetError]]` | Stop receives and release the socket. Repeated closes succeed. |

Use the existing host/port shape with literal addresses and preserve the
current `net.Address` contract. [#740](https://git.rdenadai.dev/rdenadai/sigil/issues/740)
proposes validated address primitives in
[SEP-104](https://git.rdenadai.dev/rdenadai/sigil/pulls/749). Reuse those
primitives if accepted without making UDP depend on that proposal for its
public address type.

```sigil
import std.network.net as net
import std.network.udp as udp

async fn listen_once() -> Result[udp.Datagram, net.NetError]:
    let endpoint = net.Address { host: '127.0.0.1', port: 7000 }
    let socket = try await udp.bind(endpoint)
    let packet = await udp.recv_from(socket, limit=4096)
    try await udp.close(socket)
    return packet
```

## Semantics

One receive returns one complete datagram. Empty payloads are valid.
A truncated datagram is consumed and reports a typed truncation error.
A send result reports local submission, with no guarantee of delivery or
ordering. Retain stable ownership of data until the platform has finished
using the send buffer. Enforce a finite payload and receive-limit contract
before allocating. A limit of zero, if supported by the prototype, must
distinguish an empty datagram from a larger one.

Start with one active receive per socket. Another waiter receives `Busy`
instead of allocating an application queue. Let the operating system buffer
packets while no receive is pending. If concurrent sends are accepted, the
runtime must bound their pending count or reject excess work. IPv4 and IPv6
sockets bind their own families; require an explicit later design for dual
stack and port reuse. Multicast and connected UDP are separate follow-ups.

Cancelling a pending receive detaches it without closing the socket. Closing
wakes pending operations with the runtime's documented closed or cancelled
outcome and releases the handle exactly once. A send that has already reached
the platform cannot be recalled. Sockets stay in the owning executor, like
the existing TCP handles.

## Validation

Reuse the libuv integration, explicitly handling the
[UDP receive callback's empty and truncated datagram cases](https://docs.libuv.org/en/v1.x/udp.html#c.uv_udp_recv_cb).
Use IPv4 and IPv6 loopback fixtures to measure allocations per datagram and
verify boundaries, empty payloads, limits, cancellation, competing receives
and port release. Test drop cleanup and a race between closing and a callback.
