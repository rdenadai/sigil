---
sep: 113
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Typed DNS Queries

> **Status:** proposed. Answers [#742](https://git.rdenadai.dev/rdenadai/sigil/issues/742).

## Motivation

`net.resolve(host)` answers the address lookup an application usually needs.
A program that explicitly queries DNS records also needs the record type, TTL
and a way to tell an absent name from an existing name with no answers of
the requested type.

## Proposed interfaces

Add `std.network.dns` with
`dns.lookup(name: string, kind: Kind) -> Task[Result[list[DnsRecord], DnsError]]`.
Start with three `Kind` values and corresponding typed payloads.

| Kind | Payload |
| --- | --- |
| `Kind.A` | IPv4 address |
| `Kind.Aaaa` | IPv6 address |
| `Kind.Cname` | Canonical DNS name |

Each `DnsRecord` has an owner name, a typed payload, and
`ttl_seconds: Option[int64]` for the nonnegative TTL available from the backend.
The production prototype should demonstrate that the backend exposes this value
for answer records rather than manufacturing a TTL. Validate address payloads
against the address rules of
[proposed SEP-104](https://git.rdenadai.dev/rdenadai/sigil/pulls/749). Use an
address value type if that proposal is accepted; otherwise return canonical
address text in distinct IPv4 and IPv6 variants. This does not alter socket
addresses.

```sigil
import std.network.dns as dns

async fn aliases() -> Result[list[dns.DnsRecord], dns.DnsError]:
    return await dns.lookup('www.example.test.', dns.Kind.Cname)
```

## Semantics

Query the supplied name as absolute irrespective of the final dot.
Do not apply search suffixes. First accept ASCII DNS names, including their
already encoded international labels. Validate names and record kinds before
scheduling work. A lookup uses the configured resolver and does not change
how `net.resolve` handles local hosts or search configuration.

Return only matching records from the answer to the selected question,
preserving backend order. Do not launch further application-level queries to
expand aliases or synthesize addresses. A successful empty answer is
`Ok([])`. Name absence, timeout, refusal or failure, malformed response
and cancellation remain distinguishable. Prototype whether the provider can
report those outcomes without conflating them and document when a reported
TTL reflects resolver caching. Do not expose an implicit application cache
in the first interface.

Compare a maintained async resolver against the current executor hooks. The
[c-ares query API](https://c-ares.org/docs/ares_query.html) is one candidate:
it distinguishes no-answer and no-name outcomes and documents immediate and
deferred completion. Keep callback results alive until copied, keep callbacks
short, and integrate resolver dependencies through
[SEP-094](094-native-dependencies.md). Cancellation stops delivery to the
cancelled task and releases its resources even if the backend must finish
a shared operation.

## Validation

Use a controlled local zone rather than relying on live Internet results.
Cover A, AAAA, CNAME, distinct TTLs, multiple answers, no-answer versus
no-name outcomes, timeout, cancellation and malformed records. Prove that
the existing `net.resolve` path still behaves the same. Consider MX, TXT and
NS after this answer contract is accepted.
