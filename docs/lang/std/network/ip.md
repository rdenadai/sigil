# std.network.ip

**Status: implemented.** See [SEP-104](../../../proposals/104-ip-addresses-and-cidr.md).

IPv4 and IPv6 addresses, and networks written as `192.0.2.0/24` (CIDR). The module reads and compares
them. It opens no socket and never looks up a name; [`std.network.net`](net.md) does that.

```sigil
import std.network.ip as ip

fn main() -> Result[None, Error]:
    let lan = try ip.parse_cidr('192.0.2.0/24')
    let address = try ip.parse('192.0.2.42')
    print(lan.contains(address))  # true
    return Ok(None)
```

[`41-ip-addresses.sl`](../../../examples/02-intermediate/41-ip-addresses.sl) is a longer program.

## Reading

```text
fn parse(text: string) -> Result[IpAddress, IpError]
fn parse_cidr(text: string) -> Result[Cidr, IpError]
```

`parse` reads one address, and `parse_cidr` an address, `/`, and a prefix length.

An IPv4 address is four numbers from 0 to 255 without leading zeros, such as `10.0.0.1`. An IPv6 address is
eight groups of hexadecimal digits, where `::` can stand for one run of zero groups, and the last two groups
can be written as IPv4. Spaces, ports, `[...]` and zones such as `%eth0` are errors.

`parse_cidr` wants the first address of the network: `192.0.2.42/24` is `HostBitsSet`. Use
`address.network(24)` to get `192.0.2.0/24` from an address in it.

## Addresses

Methods of `IpAddress`:

```text
fn to_string() -> string
fn is_ipv4() -> bool
fn is_ipv6() -> bool
fn is_unspecified() -> bool
fn is_loopback() -> bool
fn is_private() -> bool
fn is_link_local() -> bool
fn is_multicast() -> bool
fn unmap() -> IpAddress
fn network(prefix: int32) -> Result[Cidr, IpError]
fn equals(other: IpAddress) -> bool
fn hash() -> int64
```

`to_string` gives the canonical text: lower case, with `::` for the first longest run of zero groups. `unmap`
gives the IPv4 address of an IPv4-mapped one (`::ffff:a.b.c.d`), and any other address as it is. `network`
gives the network of that length that has the address.

`to_string()` writes no address with dots inside IPv6: `::ffff:127.0.0.1` is `::ffff:7f00:1`.

| Test | IPv4 | IPv6 |
|---|---|---|
| `is_unspecified()` | `0.0.0.0` | `::` |
| `is_loopback()` | `127.0.0.0/8` | `::1` |
| `is_private()` | `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | `fc00::/7` |
| `is_link_local()` | `169.254.0.0/16` | `fe80::/10` |
| `is_multicast()` | `224.0.0.0/4` | `ff00::/8` |

A mapped address is an IPv6 address: it is in no IPv4 network, and `::ffff:127.0.0.1` is loopback only after
`unmap()`. These tests do not say that an address can be reached, or that a program may connect to it.

## Networks

Methods of `Cidr`:

```text
fn address() -> IpAddress
fn prefix() -> int32
fn contains(address: IpAddress) -> bool
fn overlaps(other: Cidr) -> bool
fn subnets(prefix: int32) -> Result[Iterator[Cidr], IpError]
fn hosts() -> Iterator[IpAddress]
fn to_string() -> string
fn equals(other: Cidr) -> bool
fn hash() -> int64
```

`address` gives the first address, and `prefix` the length. `contains` is false for the other family, and
`overlaps` says whether an address is in both networks. `subnets` gives the parts of a longer prefix, from
the lowest.

`hosts()` leaves out the first and the last address of an IPv4 network up to `/30`, and the first of an IPv6
network up to `/126`. `/31`, `/127`, `/32` and `/128` give every address. `contains` always counts them all.

Both iterators compute each value when it is pulled, so a large network costs nothing until then:

```sigil
import std.network.ip as ip

fn main() -> Result[None, Error]:
    let everything = try ip.parse_cidr('::/0')
    for host in take(everything.hosts(), 2):
        print(host)  # ::1, then ::2
    return Ok(None)
```

`IpAddress` and `Cidr` compare with `==` and can be keys of a map and elements of a set. They have no order.

## Errors

`IpError` has a `message`, a `reason` of the enum `ip.IpReason`, and an `offset: Option[int64]`, the place in
the text in characters from 0.

| Reason | When |
|---|---|
| `InvalidAddress` | the address is wrong; the offset is where the first wrong part starts |
| `InvalidPrefix` | the prefix length is missing, signed, has a leading zero, or is out of range |
| `HostBitsSet` | a network has bits after its prefix; no offset |

A prefix that a method receives as a number has no offset either.

Designed in: [SEP-104: IP Addresses and CIDR Networks](../../../proposals/104-ip-addresses-and-cidr.md).
