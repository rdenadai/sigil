---
sep: 104
status: implemented
proposed: 2026-12-27
approved: 2026-12-29
implemented: 2026-12-30
superseded-by:
categories: [networking]
depends-on: [018, 028]
related: [064, 081]
---

# IP Addresses and CIDR Networks

> **Status:** implemented on 2026-12-30 ([#740](https://git.rdenadai.dev/rdenadai/sigil/issues/740)).

**Guide:** [std.network.ip](../lang/std/network/ip.md). **Example:** [`41-ip-addresses.sl`](../examples/02-intermediate/41-ip-addresses.sl).

## Motivation

[SEP-064](064-tcp-servers.md) and `std.network.net` already work with socket
addresses. Applications also need validated IP literals and a network
containment check they can use without opening a socket or resolving a
hostname.

## Interfaces

Add `std.network.ip` with two validated value types, `IpAddress` and `Cidr`.
Both use internal fixed-width address storage. A `Cidr` also stores a
validated prefix length. The initial constructors are the parse functions.

| Candidate interface | Behavior |
| --- | --- |
| `ip.parse(text: string) -> Result[IpAddress, IpError]` | Parse a single IPv4 or IPv6 literal. |
| `ip.parse_cidr(text: string) -> Result[Cidr, IpError]` | Parse a network address and numeric prefix length separated by one slash. |
| `address.to_string() -> string` | Render in canonical form. |
| `network.to_string() -> string` | Render its canonical address followed by the prefix length. |
| `network.contains(address: IpAddress) -> bool` | Compare the prefix bits within the same family. |

```sigil
import std.network.ip as ip

fn main() -> Result[None, Error]:
    try check_address()
    return Ok(None)

fn check_address() -> Result[None, ip.IpError]:
    let network = try ip.parse_cidr('192.0.2.0/24')
    let address = try ip.parse('192.0.2.42')
    print(network.contains(address))  # true
    return Ok(None)
```

## Semantics

IPv4 uses four decimal octets between 0 and 255. Reject leading zeros on a
multi-digit octet to keep the input unambiguous. IPv6 accepts eight hexadecimal
groups, optional zero compression with a single `::`, and a trailing
decimal IPv4 component where it supplies exactly two groups. Reject surrounding
whitespace, scope IDs, port suffixes and URI brackets. An IPv4-mapped address
retains its IPv6 family. It does not match an IPv4 network.

Canonical IPv4 uses unpadded decimal octets. Canonical IPv6 uses lowercase
hexadecimal, no leading zeros in groups, and compresses the earliest longest
run of two or more zero groups once. Render any embedded IPv4 component as
hexadecimal groups in this API. The renderer round-trips to the same value.

Prefixes range from 0 to 32 or 128, according to the family. Ensure
`/0` and full-width prefixes do not use an out-of-width shift. For a CIDR
literal, require the host bits to be zero. Report `HostBitsSet` on a value
such as `192.0.2.42/24`, instead of silently expanding the range. A distinct
masked-network constructor can be considered later. Include typed reasons
for invalid addresses and prefixes. Equal values compare by family and bits;
CIDRs also compare the prefix length. No cross-family ordering is required.

## Address and network operations

### Family and classification

Each method returns `bool`. Test the family before examining prefix bits.
These classifications are deliberately narrow so code can distinguish
private addresses, link-local addresses and loopback without a global
registry lookup.

| Method on `IpAddress` | IPv4 | IPv6 |
| --- | --- | --- |
| `is_ipv4()`, `is_ipv6()` | true, false | false, true |
| `is_unspecified()` | `0.0.0.0` | `::` |
| `is_loopback()` | `127.0.0.0/8` | `::1` |
| `is_private()` | `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | `fc00::/7` |
| `is_link_local()` | `169.254.0.0/16` | `fe80::/10` |
| `is_multicast()` | `224.0.0.0/4` | `ff00::/8` |

`address.unmap() -> IpAddress` explicitly converts an IPv4-mapped IPv6
address to its IPv4 value and otherwise returns the same value. For
`::ffff:127.0.0.1`, only the unmapped address is loopback. These tests
alone make no claim about reachability or permission to connect.

### Working with prefixes

- `address.network(prefix: int32) -> Result[Cidr, IpError]` explicitly
  clears host bits. Use this when starting with an interface address.
- `network.address() -> IpAddress` gives the lowest address.
  `network.prefix() -> int32` gives the number of fixed bits.
- `network.overlaps(other: Cidr) -> bool` tests whether any address is in
  both. Different families are disjoint. Within one family compare the
  shorter prefix, including the case of two identical networks.
- `network.subnets(prefix: int32) -> Result[Iterator[Cidr], IpError]`
  partitions in increasing address order at an absolute prefix length.
  An equal prefix yields one item. A shorter prefix or one wider than the
  family returns `InvalidPrefix` before creating a cursor.
- `network.hosts() -> Iterator[IpAddress]` visits usable host positions
  in ascending order. For IPv4 omit the lowest and highest addresses
  through /30. For IPv6 omit the subnet-router anycast position through
  /126. Include both ends for /31 and /127, and the single address for
  /32 and /128. These are enumeration conventions. `contains` always
  considers every bit pattern in the network.

## Complete examples

```sigil
import std.network.ip as ip

fn main() -> Result[None, Error]:
    try compare_networks()
    return Ok(None)

fn compare_networks() -> Result[None, ip.IpError]:
    let device = try ip.parse('192.168.10.7')
    let lan = try device.network(prefix=24)
    let other = try ip.parse_cidr('192.168.10.128/25')
    print(lan.to_string())
    print(lan.overlaps(other))
    let mapped = try ip.parse('::ffff:192.168.10.7')
    print(lan.contains(mapped))
    print(lan.contains(mapped.unmap()))
    return Ok(None)
```

This prints `192.168.10.0/24`, true, false and true. Parsing the original
device with `ip.parse_cidr('192.168.10.7/24')` would report `HostBitsSet`.

```sigil
import std.network.ip as ip

fn main() -> Result[None, Error]:
    let pool = try ip.parse_cidr('2001:db8::/126')
    let pairs = try pool.subnets(prefix=127)
    for pair in pairs:
        for host in pair.hosts():
            print(host.to_string())
    return Ok(None)
```

The two /127 networks visit four addresses, from `2001:db8::` through
`2001:db8::3`. To inspect just the beginning of a large network, use
`take(pool.hosts(), 3)`. Every call creates an independent cursor.

## Error handling

`IpError` conforms to the standard error protocol. It carries a stable
`reason`, `message: string` and `offset: Option[int64]` measured in original
Unicode scalars. Report `InvalidAddress` at the first malformed component,
`InvalidPrefix` for a missing, signed, padded, repeated or out-of-range
prefix and `HostBitsSet` only after syntax and prefix validation. Use
no offset for a numeric prefix argument. Require ASCII digits for decimal
components. Never resolve a failed literal as a hostname.

## Implementation notes and performance

Implement parsing, formatting and masking in Sigil using a family tag and
fixed-width storage. Reuse the value for typed DNS payloads. Keep ports,
scope identifiers and socket policy in the network modules. Pass
`address.to_string()` as the host of an existing `net.Address` for
unscoped literals. No resolver, native library or network access is needed.

Parse in one pass with a bounded number of group slots. Prefix tests
take fixed work. Carry the next address and the final boundary, then stop
after yielding the last value. Counting `2^128` hosts in an integer or
incrementing past the final IPv6 value is unnecessary. Iteration costs
linear time in items actually pulled and constant extra memory.

Benchmark canonical and malformed literals, mixed-family lookups and
the first 1,000 hosts of `::/0` under `tests/benchmarks/`. Compare to a
bit-by-bit reference for throughput and peak memory in both build modes.
Doubling the prefix space with the same pull limit must not increase
retained storage.

## Alternatives considered and decisions

- [Python ipaddress](https://docs.python.org/3/library/ipaddress.html)
  provides the model for `hosts`, overlap and strict network parsing.
  Accept an absolute child prefix to avoid confusion between a delta
  and a final prefix. Define private ranges explicitly for Sigil.
- [Go net/netip](https://pkg.go.dev/net/netip) informs compact values,
  family-preserving membership and explicit unmapping. Distinguish
  parsing a network from deriving one by masking an address.
- [Rust IpAddr](https://doc.rust-lang.org/std/net/enum.IpAddr.html)
  shows how one address type can expose short family and classification
  methods. Keep both families in one API so callers can process mixed
  DNS answers without separate collection types.

## Validation and scope

Test canonical round trips, malformed syntax, ambiguous IPv4, compressed
IPv6, mapped addresses, mixed families and zero/full-width masks. Generate
prefixes and compare containment to an independent bit-by-bit reference.
Check sibling disjointness, complete coverage on small networks, symmetry
of overlap and the endpoints for /30 through /32 and /126 through /128.
Test the final all-ones address and early abandonment of huge iterators.
Defer route selection, public reachability, interface enumeration and
scoped literals to separate designs.

## Revision history

### Update — 2026-12-28

- Added address classification, explicit masking and unmapping, network overlap and
  lazy subnet and host traversal. Kept parsing strict about nonzero host bits.
- Indexed the proposal under `networking` and recorded prerequisites for
  implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Accepted the IP and CIDR APIs. Existing network calls are unchanged.
- Implemented in `std.network.ip`, written in Sigil. `IpError` has the fields `reason: IpReason`,
  `message` and `offset`. The offset is `None` for `HostBitsSet` and for a numeric prefix.
- A constructor is always public ([SEP-012](012-classes.md)), so `IpAddress` and `Cidr` can be called.
  Their `requires` clauses refuse a value that no parse function or `network` would give.
