import std.network.ip as ip
import std.system.env as env

const CANONICAL = ['192.0.2.42', '255.255.255.255', '2001:db8::1', 'fe80::1ff:fe23:4567:890a', '::']
const MALFORMED = ['192.0.2.256', '1.2.3', 'example.com', '2001:db8::g', '1::2::3']
const NETWORKS = ['10.0.0.0/8', '192.0.2.0/24', '2001:db8::/32', 'fc00::/7']
const ADDRESSES = ['10.1.2.3', '192.0.3.1', '2001:db8::42', 'fd00::1', '::ffff:10.1.2.3']

fn main() -> Result[None, Error]:
    let args = env.args()
    let kind = args.get(0)
    let count = int32(args.get(1))
    let total: int64 = 0
    if kind == 'canonical' or kind == 'malformed':
        let texts = kind == 'canonical' ? CANONICAL : MALFORMED
        for index in 0..count:
            match ip.parse(texts.get(index % 5)):
                Ok(found) => total += found.to_string().len()
                Err(error) => total += error.offset ?? 0
    else if kind == 'lookups':
        let networks: list[ip.Cidr] = []
        for text in NETWORKS:
            networks.append(try ip.parse_cidr(text))
        let addresses: list[ip.IpAddress] = []
        for text in ADDRESSES:
            addresses.append(try ip.parse(text))
        for index in 0..count:
            if networks.get(index % 4).contains(addresses.get(index % 5)):
                total += 1
    else if kind == 'reference':
        let networks: list[list[bool]] = []
        let lengths: list[int32] = []
        for text in NETWORKS:
            let network = try ip.parse_cidr(text)
            networks.append(bits(network.address()))
            lengths.append(network.prefix())
        let addresses: list[list[bool]] = []
        for text in ADDRESSES:
            addresses.append(bits(try ip.parse(text)))
        for index in 0..count:
            if contains(networks.get(index % 4), lengths.get(index % 4), addresses.get(index % 5)):
                total += 1
    else:
        # `kind` is a network, and `count` is how many of its hosts to pull.
        for host in take((try ip.parse_cidr(kind)).hosts(), count):
            total += host.is_unspecified() ? 0 : 1
    print(total)
    return Ok(None)

# The bits of the address, the first first, read from its canonical text
fn bits(address: ip.IpAddress) -> list[bool]:
    let text = address.to_string()
    let found: list[bool] = []
    if address.is_ipv4():
        for part in text.split('.'):
            append_bits(found, int32(part), 8)
        return found
    let halves = text.split('::')
    let head = groups(halves.get(0))
    let tail = halves.len() == 2 ? groups(halves.get(1)) : []
    for group in head:
        append_bits(found, group, 16)
    for _ in 0..8 - head.len() - tail.len():
        append_bits(found, 0, 16)
    for group in tail:
        append_bits(found, group, 16)
    return found

fn groups(text: string) -> list[int32]:
    let found: list[int32] = []
    if text == '':
        return found
    for part in text.split(':'):
        let value: int32 = 0
        for digit in part:
            value := value * 16 + int32('0123456789abcdef'.find(string(digit)) ?? 0)
        found.append(value)
    return found

fn append_bits(found: list[bool], value: int32, count: int32) -> None:
    for place in 0..count:
        found.append((value >> (count - 1 - place)) & 1 == 1)

# An IPv4 address has 32 bits and an IPv6 one 128, so the lengths tell the families apart.
fn contains(network: list[bool], prefix: int32, address: list[bool]) -> bool:
    if network.len() != address.len():
        return false
    for place in 0..prefix:
        if network.get(place) != address.get(place):
            return false
    return true
