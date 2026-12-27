---
sep: 104
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# IP Addresses and CIDR Networks

> **Status:** proposed. Answers [#740](https://git.rdenadai.dev/rdenadai/sigil/issues/740).

## Motivation

[SEP-064](064-tcp-servers.md) and `std.network.net` already work with socket
addresses. Applications also need validated IP literals and a network
containment check they can use without opening a socket or resolving a
hostname.

## Proposed interfaces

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

fn main() -> Result[None, ip.IpError]:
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

## Scope and validation

Keep `net.Address` and existing TCP/HTTP interfaces. DNS resolution, sockets,
route selection, network enumeration and security policy remain separate.
Use pure Sigil parsing, formatting and masking without native dependencies.

Test canonical round trips, malformed syntax, ambiguous IPv4, compressed IPv6,
mapped addresses, mixed families, prefix bounds and zero/full-width masks.
Add tests that generate valid addresses and compare containment to a
bit-by-bit reference. If an implementation uses signed storage for groups or
words, include boundary tests for the highest bit of each word.
