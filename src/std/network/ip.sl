module std.network.ip

# IPv4 and IPv6 addresses and CIDR networks (SEP-104). Nothing here opens a socket or resolves a name.
#
# Both families are 128 bits in two `int64`: `high` has the first 64. An IPv4 address is the last 32 bits of `low`,
# so a prefix of IPv4 is a prefix of 128 bits that is 96 longer, and one set of masks serves both.

import std.formats.encoding as encoding

export enum IpReason:
    InvalidAddress
    InvalidPrefix
    HostBitsSet

# `offset` counts the characters of the text from 0, when the error has a place in a text.
export record IpError:
    reason: IpReason
    message: string
    offset: Option[int64] = None

const WORD: int64 = 0xffffffff
const ONES: int64 = -1

# A constructor is always public (SEP-012), so both classes require what `parse` and `network` give.
export class IpAddress:
    ipv4: bool
    high: int64
    low: int64

    fn new(ipv4: bool, high: int64, low: int64):
        requires not ipv4 or (high == 0 and low >> 32 == 0)
        self.ipv4 = ipv4
        self.high = high
        self.low = low

    pub fn is_ipv4(self) -> bool:
        return self.ipv4

    pub fn is_ipv6(self) -> bool:
        return not self.ipv4

    pub fn is_unspecified(self) -> bool:
        return self.high == 0 and self.low == 0

    pub fn is_loopback(self) -> bool:
        return self.ipv4 ? self.low >> 24 == 127 : self.high == 0 and self.low == 1

    pub fn is_private(self) -> bool:
        if self.ipv4:
            return self.low >> 24 == 10 or self.low >> 20 == 0xac1 or self.low >> 16 == 0xc0a8
        return self.high >> 57 == 0x7e  # fc00::/7

    pub fn is_link_local(self) -> bool:
        return self.ipv4 ? self.low >> 16 == 0xa9fe : self.high >> 54 == 0x3fa  # fe80::/10

    pub fn is_multicast(self) -> bool:
        return self.ipv4 ? self.low >> 28 == 0xe : self.high >> 56 == 0xff

    # The IPv4 address of `::ffff:a.b.c.d`, and any other address as it is
    pub fn unmap(self) -> IpAddress:
        if not self.ipv4 and self.high == 0 and self.low >> 32 == 0xffff:
            return IpAddress(true, 0, self.low & WORD)
        return self

    # The network of this address: the bits after the prefix become zero.
    pub fn network(self, prefix: int32) -> Result[Cidr, IpError]:
        try checked_prefix(prefix, 0, width(self.ipv4))
        let fixed = prefix + 128 - width(self.ipv4)
        let base = IpAddress(self.ipv4, self.high & high_mask(fixed), self.low & low_mask(fixed))
        return Ok(Cidr(base, prefix))

    pub fn to_string(self) -> string:
        return self.ipv4 ? dotted(self.low) : colons(self.high, self.low)

    pub fn equals(self, other: IpAddress) -> bool:
        return self.ipv4 == other.ipv4 and self.high == other.high and self.low == other.low

    pub fn hash(self) -> int64:
        return hash((self.ipv4, self.high, self.low))

export class Cidr:
    base: IpAddress
    length: int32

    fn new(base: IpAddress, length: int32):
        requires is_network(base, length)
        self.base = base
        self.length = length

    pub fn address(self) -> IpAddress:
        return self.base

    pub fn prefix(self) -> int32:
        return self.length

    pub fn contains(self, address: IpAddress) -> bool:
        return address.ipv4 == self.base.ipv4 and shares(self.base, address, self.fixed())

    pub fn overlaps(self, other: Cidr) -> bool:
        let shorter = min(self.fixed(), other.fixed())
        return other.base.ipv4 == self.base.ipv4 and shares(self.base, other.base, shorter)

    # The networks of `prefix` bits that make this one, from the lowest
    pub fn subnets(self, prefix: int32) -> Result[Iterator[Cidr], IpError]:
        try checked_prefix(prefix, self.length, width(self.base.ipv4))
        return Ok(self.parts(prefix))

    # Without the first and the last address of an IPv4 network, and the first of an IPv6 one, when it has more than two
    pub fn hosts(self) -> Iterator[IpAddress]:
        let ipv4 = self.base.ipv4
        let fixed = self.fixed()
        let high = self.base.high
        let low = self.base.low
        let last_high = high | ~high_mask(fixed)
        let last_low = low | ~low_mask(fixed)
        if fixed <= 126:
            low := low | 1
            if ipv4:
                last_low := last_low & -2
        loop:
            yield IpAddress(ipv4, high, low)
            if low == last_low and high == last_high:
                return
            low := plus(low, 1)
            if low == 0:
                high := plus(high, 1)

    pub fn to_string(self) -> string:
        return `{self.base.to_string()}/{self.length}`

    pub fn equals(self, other: Cidr) -> bool:
        return self.length == other.length and self.base.equals(other.base)

    pub fn hash(self) -> int64:
        return hash((self.base.hash(), self.length))

    fn parts(self, prefix: int32) -> Iterator[Cidr]:
        let ipv4 = self.base.ipv4
        let fixed = self.fixed()
        let part = prefix + 128 - width(ipv4)
        let free = 128 - part  # The bits of an address within one part
        let high = self.base.high
        let low = self.base.low
        let last_high = high | (~high_mask(fixed) & high_mask(part))
        let last_low = low | (~low_mask(fixed) & low_mask(part))
        loop:
            yield Cidr(IpAddress(ipv4, high, low), prefix)
            if low == last_low and high == last_high:
                return
            # The bits below `free` are zero, so the sum carries only when it gives zero.
            if free < 64:
                low := plus(low, int64(1) << int64(free))
                if low == 0:
                    high := plus(high, 1)
            else:
                high := plus(high, int64(1) << int64(free - 64))

    fn fixed(self) -> int32:
        return self.length + 128 - width(self.base.ipv4)

export fn parse(text: string) -> Result[IpAddress, IpError]:
    let data = encoding.utf8(text)
    return parsed(data, data.len())

# The host bits of the address have to be zero: `192.0.2.0/24`, not `192.0.2.42/24`.
export fn parse_cidr(text: string) -> Result[Cidr, IpError]:
    let data = encoding.utf8(text)
    let slash: int64 = 0
    loop slash < data.len() and data.get(slash) != b'/':
        slash += 1
    let address = try parsed(data, slash)
    if slash == data.len():
        return Err(bad_prefix('expected \'/\' and a prefix length', slash))
    let start = slash + 1
    let prefix: int32 = 0
    for place in start..data.len():
        let digit = data.get(place)
        if not (b'0' <= digit <= b'9'):
            return Err(bad_prefix('expected a digit', place))
        prefix := min(prefix * 10 + int32(digit - b'0'), 1000)
    if start == data.len():
        return Err(bad_prefix('expected a prefix length', start))
    if data.len() - start > 1 and data.get(start) == b'0':
        return Err(bad_prefix('a prefix length has no leading zero', start))
    if prefix > width(address.ipv4):
        return Err(bad_prefix(`a prefix length is at most {width(address.ipv4)}`, start))
    if not is_network(address, prefix):
        return Err(IpError { reason: IpReason.HostBitsSet, message: `the address has bits after the /{prefix} prefix` })
    return Ok(Cidr(address, prefix))

# Whether the prefix fits the family and the bits after it are zero
fn is_network(address: IpAddress, prefix: int32) -> bool:
    if not (0 <= prefix <= width(address.ipv4)):
        return false
    let fixed = prefix + 128 - width(address.ipv4)
    return address.high & ~high_mask(fixed) == 0 and address.low & ~low_mask(fixed) == 0

# The address in the first `end` bytes of `data`
fn parsed(data: list[byte], end: int64) -> Result[IpAddress, IpError]:
    for place in 0..end:
        if data.get(place) == b':':
            return parsed_ipv6(data, end)
    let low = try parsed_ipv4(data, 0, end)
    return Ok(IpAddress(true, 0, low))

# Four decimal octets from `start` to `end`
fn parsed_ipv4(data: list[byte], start: int64, end: int64) -> Result[int64, IpError]:
    let value: int64 = 0
    let place = start
    for octet in 0..4:
        if octet > 0:
            if place == end or data.get(place) != b'.':
                return Err(bad_address('expected \'.\'', place))
            place += 1
        let first = place
        let number: int64 = 0
        loop place < end and b'0' <= data.get(place) <= b'9' and place - first < 4:
            number := number * 10 + int64(data.get(place) - b'0')
            place += 1
        if place == first or (place < end and data.get(place) != b'.'):
            return Err(bad_address('expected a number from 0 to 255', first))
        if number > 255:
            return Err(bad_address('expected a number from 0 to 255', first))
        if place - first > 1 and data.get(first) == b'0':
            return Err(bad_address('a number of an address has no leading zero', first))
        value := (value << 8) | number
    if place != end:
        return Err(bad_address('expected the end of the address', place))
    return Ok(value)

fn parsed_ipv6(data: list[byte], end: int64) -> Result[IpAddress, IpError]:
    let groups: list[int64] = []
    let gap: int64 = -1  # Where `::` is, as a number of groups
    let place: int64 = 0
    if end >= 2 and data.get(0) == b':' and data.get(1) == b':':
        gap := 0
        place := 2
    loop place < end:
        let limit: int64 = gap < 0 ? 8 : 7
        if groups.len() >= limit:
            return Err(bad_address('too many groups', place))
        let first = place
        let group: int64 = 0
        loop place < end and hex_value(data.get(place)) >= 0 and place - first < 5:
            group := group * 16 + hex_value(data.get(place))
            place += 1
        if place < end and data.get(place) == b'.':
            if groups.len() + 2 > limit:
                return Err(bad_address('too many groups', first))
            let tail = try parsed_ipv4(data, first, end)
            groups.append(tail >> 16)
            groups.append(tail & 0xffff)
            break
        if place == first or place - first > 4 or (place < end and data.get(place) != b':'):
            return Err(bad_address('expected a group of 1 to 4 hexadecimal digits', first))
        groups.append(group)
        if place == end:
            break
        place += 1
        if place < end and data.get(place) == b':':
            if gap >= 0 or groups.len() == 8:
                return Err(bad_address('unexpected \'::\'', place - 1))
            gap := groups.len()
            place += 1
        else if place == end:
            return Err(bad_address('expected a group', place))
    if gap < 0 and groups.len() != 8:
        return Err(bad_address('expected 8 groups', end))
    let high: int64 = 0
    let low: int64 = 0
    let zeros = 8 - groups.len()
    for slot in int64(0)..8:
        let group: int64 = 0
        if gap < 0 or slot < gap:
            group := groups.get(slot)
        else if slot >= gap + zeros:
            group := groups.get(slot - zeros)
        if slot < 4:
            high := (high << 16) | group
        else:
            low := (low << 16) | group
    return Ok(IpAddress(false, high, low))

# The value of a hexadecimal digit, or -1
pure fn hex_value(digit: byte) -> int64:
    if b'0' <= digit <= b'9':
        return int64(digit - b'0')
    if b'a' <= digit <= b'f':
        return int64(digit - b'a') + 10
    if b'A' <= digit <= b'F':
        return int64(digit - b'A') + 10
    return -1

fn dotted(low: int64) -> string:
    return `{low >> 24}.{(low >> 16) & 255}.{(low >> 8) & 255}.{low & 255}`

# Lower case, and `::` for the first of the longest runs of two or more zero groups
fn colons(high: int64, low: int64) -> string:
    let groups: list[int64] = []
    for slot in int64(0)..8:
        let half = slot < 4 ? high : low
        groups.append((half >> (48 - slot % 4 * 16)) & 0xffff)
    let start: int64 = -1
    let longest: int64 = 1
    let run: int64 = 0
    for slot in int64(0)..8:
        run := groups.get(slot) == 0 ? run + 1 : 0
        if run > longest:
            longest := run
            start := slot - run + 1
    let text: list[byte] = []
    let slot: int64 = 0
    loop slot < 8:
        if slot == start:
            text.append(b':')
            text.append(b':')
            slot += longest
            continue
        if slot > 0 and slot != start + longest:
            text.append(b':')
        append_hex(text, groups.get(slot))
        slot += 1
    return encoding.from_utf8_lossy(text)

fn append_hex(text: list[byte], group: int64) -> None:
    let started = false
    for shift in [int64(12), 8, 4, 0]:
        let digit = (group >> shift) & 15
        if digit != 0 or started or shift == 0:
            text.append(byte(digit < 10 ? digit + b'0' : digit - 10 + b'a'))
            started := true

pure fn width(ipv4: bool) -> int32:
    return ipv4 ? 32 : 128

# The masks of the first `fixed` bits of the 128. A shift by 64 is an error, so 0 has its own case.
pure fn high_mask(fixed: int32) -> int64:
    if fixed == 0:
        return 0
    return fixed >= 64 ? ONES : ONES << int64(64 - fixed)

pure fn low_mask(fixed: int32) -> int64:
    return high_mask(max(fixed - 64, 0))

fn shares(one: IpAddress, other: IpAddress, fixed: int32) -> bool:
    return (one.high ^ other.high) & high_mask(fixed) == 0 and (one.low ^ other.low) & low_mask(fixed) == 0

# `+` that wraps around, for two halves of an address
pure fn plus(one: int64, other: int64) -> int64:
    let low = (one & WORD) + (other & WORD)
    let high = (one >> 32) + (other >> 32) + (low >> 32)
    return (high << 32) | (low & WORD)

fn checked_prefix(prefix: int32, lowest: int32, highest: int32) -> Result[None, IpError]:
    if lowest <= prefix <= highest:
        return Ok(None)
    let message = `expected a prefix length from {lowest} to {highest}, not {prefix}`
    return Err(IpError { reason: IpReason.InvalidPrefix, message: message })

fn bad_address(message: string, offset: int64) -> IpError:
    return IpError { reason: IpReason.InvalidAddress, message: message, offset: offset }

fn bad_prefix(message: string, offset: int64) -> IpError:
    return IpError { reason: IpReason.InvalidPrefix, message: message, offset: offset }
