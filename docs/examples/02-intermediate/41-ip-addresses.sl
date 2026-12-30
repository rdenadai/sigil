# IP addresses and networks, without a socket or a name lookup

import std.network.ip as ip
from std.network.ip import IpAddress, IpError

fn describe(text: string) -> string:
    return match ip.parse(text):
        Ok(address) => `{address} {kind(address.unmap())}`
        Err(error) => `'{text}': {error.message}, at {error.offset ?? 0}`

fn kind(address: IpAddress) -> string:
    if address.is_loopback():
        return 'loopback'
    if address.is_private():
        return 'private'
    return address.is_multicast() ? 'multicast' : 'other'

fn main() -> Result[None, Error]:
    print(describe('192.168.10.7'))
    print(describe('2001:0DB8:0:0:0:0:0:1'))
    print(describe('::ffff:127.0.0.1'))
    print(describe('192.168.010.7'))

    # `parse_cidr` refuses bits after the prefix, and `network` removes them.
    match ip.parse_cidr('192.168.10.7/24'):
        Ok(found) => print(found)
        Err(error) => print(error.message)
    let device = try ip.parse('192.168.10.7')
    let lan = try device.network(prefix=24)
    let other = try ip.parse_cidr('192.168.10.128/25')
    print(lan)
    print(lan.overlaps(other))

    # An IPv4-mapped address is an IPv6 one until `unmap`.
    let mapped = try ip.parse('::ffff:192.168.10.7')
    print(lan.contains(mapped))
    print(lan.contains(mapped.unmap()))

    let pool = try ip.parse_cidr('2001:db8::/126')
    for pair in try pool.subnets(prefix=127):
        for host in pair.hosts():
            print(host)

    # Only what is pulled is computed, also in the network of every address.
    let everything = try ip.parse_cidr('::/0')
    for host in take(everything.hosts(), 2):
        print(host)
    return Ok(None)
