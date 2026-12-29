---
sep: 113
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [networking, concurrency]
depends-on: [040, 064, 068, 094]
related: [061, 112]
---

# Typed DNS Queries

> **Status:** accepted. Answers [#742](https://git.rdenadai.dev/rdenadai/sigil/issues/742).

## Motivation

`net.resolve(host)` answers the address lookup an application usually needs.
A program that explicitly queries DNS records also needs the record type, TTL
and a way to tell an absent name from an existing name with no answers of
the requested type.

Mail routing needs MX priorities. Service discovery needs SRV weights and
ports. An administrator may need TXT bytes exactly as published. Returning
all answers as strings would force every application to parse them again.

## Proposed interfaces

Add `std.network.dns`. The general operation is
`lookup(name: string, kind: Kind) -> Task[Result[list[DnsRecord], DnsError]]`.
Each returned record owns `owner: string`, `ttl_seconds: int64` and
`data: Payload`. Each `Kind` selects one variant of the same name in
`Payload`. The variant determines which fields exist.

| Kind | Fields of the payload |
|---|---|
| `A` | `address: IpAddress` of family IPv4 |
| `Aaaa` | `address: IpAddress` of family IPv6 |
| `Cname` | `target: string` canonical name |
| `Mx` | `preference: int32`, `exchange: string` |
| `Txt` | `parts: list[list[byte]]` in wire order, including empty parts |
| `Ns` | `server: string` |
| `Ptr` | `target: string` for the queried owner |
| `Srv` | `priority: int32`, `weight: int32`, `port: int32`, `target: string` |
| `Soa` | `primary: string`, `mailbox: string` and `serial`, `refresh`, `retry`, `expire`, `minimum` as `int64` |
| `Caa` | `flags: int32`, `tag: string`, `value: list[byte]` |

Use the address type of
[proposed SEP-104](https://git.rdenadai.dev/rdenadai/sigil/pulls/749).
Land that type before implementing these payloads. Add SEP-104 to
`depends-on` when its file joins this branch. Preserve unsigned
16-bit fields as nonnegative `int32` and 32-bit fields as nonnegative
`int64`. SOA mailbox stays a DNS name. Preserve CAA flags, including
unrecognized bits. Never assume TXT or CAA data is UTF-8.

### Convenience functions

Each helper performs one `lookup` and projects its successful payloads
in response order. Preserve duplicates, empty results, error reasons,
cancellation and executor limits. Use `lookup` for owner names and TTLs.

- `dns.ipv4(name: string) -> Task[Result[list[IpAddress], DnsError]]`
  selects A records.
- `dns.ipv6(name: string) -> Task[Result[list[IpAddress], DnsError]]`
  selects AAAA records.
- `dns.reverse(address: IpAddress) -> Task[Result[list[string], DnsError]]`
  returns all absolute PTR targets. Reverse the four IPv4 octets under
  `in-addr.arpa.` or all 32 IPv6 hexadecimal digits under `ip6.arpa.`.
  Preserve mapped IPv6 addresses unless the caller explicitly uses
  `unmap()`.

## Complete examples

In a local test zone, configure `example.test.` with a single MX record of
preference 10, target `mail.example.test.` and TTL 60. A fresh, uncached
answer prints its owner, lifetime and typed payload.

```sigil
import std.network.dns as dns

async fn main() -> Result[None, Error]:
    try await lookup_mail()
    return Ok(None)

async fn lookup_mail() -> Result[None, dns.DnsError]:
    let records = try await dns.lookup('example.test.', dns.Kind.Mx)
    for answer in records:
        print(answer.owner)
        print(answer.ttl_seconds)
        print(answer.data)
    return Ok(None)
```

With an A record for 192.0.2.42 and its corresponding PTR, the following
program prints the address and the absolute name `example.test.`.

```sigil
import std.network.dns as dns

async fn main() -> Result[None, Error]:
    try await lookup_names()
    return Ok(None)

async fn lookup_names() -> Result[None, dns.DnsError]:
    let addresses = try await dns.ipv4('example.test.')
    for address in addresses:
        print(address.to_string())
        let names = try await dns.reverse(address)
        for name in names:
            print(name)
    return Ok(None)
```

For reverse DNS, query `dns.lookup('42.2.0.192.in-addr.arpa.', dns.Kind.Ptr)`
for 192.0.2.42. For service discovery, use
`dns.lookup('_chat._tcp.example.test.', dns.Kind.Srv)`. The caller decides
how to select a service from its weighted answers.

## Semantics

Use the system-configured recursive resolver through c-ares. Always query
the absolute name in the Internet class, irrespective of a final dot.
No search suffixes or hosts-file lookup apply. Keep `net.resolve` unchanged.
Accept root `.` and ASCII labels with letters, digits, underscores or hyphens,
including pre-encoded internationalized labels. Check 1–63 bytes per label
and at most 255 encoded bytes including length octets and root. Reject
embedded NUL, whitespace, additional empty labels and unencoded Unicode
before scheduling work. Return absolute names with a final dot. Preserve
root targets such as `.` in service records. Escape non-presentation octets
in returned labels as a backslash and three decimal digits.

Select only matching records in the answer section for the question or
owners reachable along its answer's alias chain. Preserve response order
and multiplicity. Ignore unrelated owners, authority and additional records.
Bound chain traversal by the answer count and reject cycles. Never issue
a second application lookup to expand aliases. Report each record's TTL
as delivered, including zero or a remaining lifetime after resolver caching.
There is no extra Sigil cache and no promise of an authoritative original TTL.

## Errors and cancellation

`Ok([])` means a successful response without matching data, including
`ARES_ENODATA`. Map `ARES_ENOTFOUND` to `NameNotFound`. Other
`DnsError.reason` values include `InvalidName`, `TimedOut`, `Refused`,
`ServerFailure`, `MalformedResponse`, `Backpressure` and
`ResolverFailure`. Preserve distinctions the backend supplies. An
undifferentiated provider failure cannot establish absence. Reject malformed
matching payloads as a whole, including a missing TTL.

Use [SEP-068](068-time-limits.md) for a caller deadline. Its timeout
wraps the lookup result separately from provider timeout. Task cancellation
withdraws the delivery target immediately. A callback that arrives later
only releases retained resources. Never cancel a shared channel to stop
one lookup.

## Implementation notes

Use the [c-ares query API](https://c-ares.org/docs/ares_query.html)
and [typed record accessors](https://c-ares.org/docs/ares_dns_rr.html).
Integrate channel sockets and timers with the existing executor. Register
state before submission because callbacks can complete inline. Copy
provider-owned data during the callback and defer conversion and wakeup to
the executor, outside the channel lock. Shutdown must drain callbacks and
timers before freeing their state.

Check c-ares only for programs using DNS under
[SEP-094](094-native-dependencies.md). Probe `ares_query_dnsrec` (introduced
in 1.28.0) and the accessors needed for all ten types, including multipart
TXT. Pin the lowest verified release after compatibility testing. A partial
installation must produce a build diagnostic naming the missing capability.

### Backend acceptance

Record a build-and-run matrix in #742 for the proposed minimum release,
its predecessor and a current supported release. The query entry point's
version alone cannot establish complete record support. Compile and link
all required accessors, then run deterministic local responses for each
of the ten kinds. Check that a TXT answer with three parts, including
an empty middle part and binary octets, round-trips without concatenation.
Compare each helper with a projection of the matching fixture and count
one application query per call. Include mapped addresses and IPv6 PTR.

Publish finite per-executor limits for in-flight queries and retained
response bytes after measuring the prototype. Test both boundaries and
one request beyond capacity. Run cancellation and shutdown with pending
callbacks under sanitizers, including a callback delivered after withdrawal.
Require zero leaked state, no second delivery and successful reuse of the
released capacity. Keep these tests independent of public DNS.

## Decisions and alternatives considered

Use c-ares for all ten kinds. A host lookup cannot represent SOA or MX
data. Implementing a separate DNS transport in Sigil would duplicate retry
handling and platform integration. Keep resolver overrides, DNSSEC validation
and application cache policy out of the first contract.

## Performance and validation

Index answers by owner once, then walk aliases and filter in original order.
Target linear time and memory in expanded answer bytes. Bound per-query
storage and concurrent requests, including cancelled requests awaiting
callbacks. Return `Backpressure` before exceeding the executor budget.
Measure throughput, tail latency, RSS and event-loop delay at different
concurrency levels against direct c-ares with the same local resolver.

Use a deterministic local zone covering every variant, binary TXT parts,
TTL zero, unsigned maxima, empty answers, absent names, malformed replies,
refusals, multiple owners and alias cycles. Simulate inline completion,
timeout, cancellation with a sibling query and shutdown. Verify separately
that applications using only `net.resolve` still build without c-ares.

## Revision history

### Update — 2026-12-28

- Expanded c-ares lookup to ten record types.
- Added IPv4, IPv6 and reverse helpers and a provider compatibility test plan
  including cancellation and multipart TXT records.
- Indexed the proposal under `networking`, `concurrency` and recorded prerequisites
  for implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Recorded design approval for [PR #751](https://git.rdenadai.dev/rdenadai/sigil/pulls/751).
  Implementation and validation are pending.
