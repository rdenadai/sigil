module std.formats.uuid

import std.formats.encoding as encoding
import std.chrono.time as time

# 36 characters in lower case, as RFC 9562 writes them
export type Uuid = string where is_uuid(value)

export record UuidError:
    message: string

# The namespaces for `v5` and `v3`
export const DNS: Uuid = '6ba7b810-9dad-11d1-80b4-00c04fd430c8'
export const URL: Uuid = '6ba7b811-9dad-11d1-80b4-00c04fd430c8'
export const OID: Uuid = '6ba7b812-9dad-11d1-80b4-00c04fd430c8'
export const X500: Uuid = '6ba7b814-9dad-11d1-80b4-00c04fd430c8'

export const NIL: Uuid = '00000000-0000-0000-0000-000000000000'
export const MAX: Uuid = 'ffffffff-ffff-ffff-ffff-ffffffffffff'

const WORD: int64 = 0xffffffff
const LOW_62_BITS: int64 = 0x3fffffffffffffff
const NO_VERSION: int64 = -61441  # Every bit but the four of 0xf000
const RFC_9562: int64 = -9223372036854775807 - 1  # The first two bits of the second half are 10.

pure fn is_uuid(text: string) -> bool:
    let data = encoding.utf8(text)
    if data.len() != 36:
        return false
    for place in 0..36:
        let next = data.get(place)
        if is_dash(place):
            if next != b'-':
                return false
        else if not is_digit(next):
            return false
    return true

pure fn is_dash(place: int32) -> bool:
    return place == 8 or place == 13 or place == 18 or place == 23

export fn v4() -> Uuid:
    return versioned(random_bits(), random_bits(), 4)

# What the last `v7` of this thread had
let last_time: int64 = 0
let last_start: int64 = 0  # 12 bits
let last_end: int64 = 0  # 62 bits

# The time in milliseconds, and then random bits. In the same millisecond, or when the clock goes back, the bits count
# on from the last ones by a random step.
export fn v7() -> Uuid:
    let now = time.now().since_epoch().nanoseconds() // 1000000
    let bits = random_bits()
    if now > last_time:
        last_time := now
        last_start := random_bits() & 0xfff
        last_end := bits & LOW_62_BITS
    else:
        last_end += 1 + (bits & WORD)
        if last_end > LOW_62_BITS:
            last_end := last_end & LOW_62_BITS
            last_start += 1
            if last_start > 0xfff:
                last_start := 0
                last_time += 1
    return versioned((last_time << 16) | last_start, last_end, 7)

# The same name in the same namespace always gives the same one.
export pure fn v5(namespace: Uuid, name: string) -> Uuid:
    let words = sha1(named(namespace, name))
    return versioned((words.get(0) << 32) | words.get(1), (words.get(2) << 32) | words.get(3), 5)

# As `v5`, for systems that already use this version
export pure fn v3(namespace: Uuid, name: string) -> Uuid:
    let words = md5(named(namespace, name))
    return versioned((words.get(0) << 32) | words.get(1), (words.get(2) << 32) | words.get(3), 3)

# Accepts what other programs write: upper case, `{...}`, `urn:uuid:...`, and digits without `-`.
export pure fn parse(text: string) -> Result[Uuid, UuidError]:
    let data = encoding.utf8(text)
    let start: int64 = 0
    let end = data.len()
    if end > 0 and data.get(0) == b'{':
        if data.get(end - 1) != b'}':
            return Err(problem('expected \'}\' at the end'))
        start := 1
        end -= 1
    else if starts_with_urn(data):
        start := 9
    let dashed = end - start == 36
    if not dashed and end - start != 32:
        return Err(problem('expected 32 digits, or 36 characters with `-`'))
    let found: list[byte] = []
    for place in 0..36:
        if is_dash(place):
            found.append(b'-')
            if dashed:
                if data.get(start) != b'-':
                    return Err(problem(`expected '-' at position {start}`))
                start += 1
            continue
        let next = data.get(start)
        let digit = next >= b'A' and next <= b'F' ? byte(next | 0x20) : next
        if not is_digit(digit):
            return Err(problem(`expected a digit at position {start}`))
        found.append(digit)
        start += 1
    return Ok(Uuid(encoding.from_utf8_lossy(found)))

pure fn starts_with_urn(data: list[byte]) -> bool:
    if data.len() < 9:
        return false
    let prefix = encoding.utf8('urn:uuid:')
    for place in 0..9:
        if (data.get(place) | 0x20) != (prefix.get(place) | 0x20):
            return false
    return true

pure fn problem(what: string) -> UuidError:
    return UuidError { message: `parse: {what}` }

# 1 to 8, or 0 when the text follows no version of RFC 9562, as `NIL` and `MAX`
export pure fn version(id: Uuid) -> int32:
    let data = encoding.utf8(id)
    let variant = data.get(19)
    let found = data.get(14) - b'0'
    if found > 8 or (variant != b'8' and variant != b'9' and variant != b'a' and variant != b'b'):
        return 0
    return found

# The 16 bytes, the first digits first
export pure fn to_bytes(id: Uuid) -> list[byte]:
    return match encoding.from_hex(id.replace('-', '')):
        Ok(data) => data
        Err(_) => []  # The digits of an Uuid are right.

export pure fn from_bytes(data: list[byte]) -> Result[Uuid, UuidError]:
    if data.len() != 16:
        return Err(UuidError { message: `from_bytes: expected 16 bytes but got {data.len()}` })
    return Ok(text_of(joined(data, 0, 8), joined(data, 8, 8)))

pure fn is_digit(value: byte) -> bool:
    return (value >= b'0' and value <= b'9') or (value >= b'a' and value <= b'f')

# The UUID with these two halves, where the version and the variant take the place of six bits
pure fn versioned(first: int64, second: int64, version: int64) -> Uuid:
    return text_of((first & NO_VERSION) | (version << 12), (second & LOW_62_BITS) | RFC_9562)

pure fn text_of(first: int64, second: int64) -> Uuid:
    let found: list[byte] = []
    for place in int64(0)..32:
        if place == 8 or place == 12 or place == 16 or place == 20:
            found.append(b'-')
        let half = place < 16 ? first : second
        let digit = (half >> (60 - place % 16 * 4)) & 15
        found.append(byte(digit < 10 ? digit + b'0' : digit - 10 + b'a'))
    return Uuid(encoding.from_utf8_lossy(found))

# Up to eight bytes as one number, the highest first
pure fn joined(data: list[byte], start: int64, count: int64) -> int64:
    let found: int64 = 0
    for place in start..start + count:
        found := (found << 8) | data.get(place)
    return found

pure fn named(namespace: Uuid, name: string) -> list[byte]:
    let data = to_bytes(namespace)
    for value in encoding.utf8(name):
        data.append(value)
    return data

# SHA-1 and MD5 stay in this module: both are broken, and only these two versions of a UUID still need them. Each
# function gives 32-bit numbers, and keeps what fits in them.

# The data, a 1 bit, zeros, and at the end the length in bits, as blocks of 64 bytes
pure fn padded(data: list[byte], highest_first: bool) -> list[byte]:
    let bits = data.len() * 8
    let blocks = [...data, byte(0x80)]
    loop blocks.len() % 64 != 56:
        blocks.append(byte(0))
    for place in int64(0)..8:
        blocks.append(byte((bits >> ((highest_first ? 7 - place : place) * 8)) & 0xff))
    return blocks

pure fn rotated(value: int64, count: int64) -> int64:
    return ((value << count) | (value >> (32 - count))) & WORD

pure fn sha1(data: list[byte]) -> list[int64]:
    let blocks = padded(data, true)
    let state: list[int64] = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0]
    for block in 0..blocks.len() // 64:
        let words: list[int64] = []
        for place in int64(0)..80:
            if place < 16:
                words.append(joined(blocks, block * 64 + place * 4, 4))
            else:
                let mixed = words.get(place - 3) ^ words.get(place - 8) ^ words.get(place - 14) ^ words.get(place - 16)
                words.append(rotated(mixed, 1))
        let a = state.get(0)
        let b = state.get(1)
        let c = state.get(2)
        let d = state.get(3)
        let e = state.get(4)
        for place in 0..80:
            let chosen = b ^ c ^ d
            let constant: int64 = 0x6ed9eba1
            if place < 20:
                chosen := (b & c) | (~b & d)
                constant := 0x5a827999
            else if 40 <= place < 60:
                chosen := (b & c) | (b & d) | (c & d)
                constant := 0x8f1bbcdc
            else if place >= 60:
                constant := 0xca62c1d6
            let next = (rotated(a, 5) + chosen + e + constant + words.get(place)) & WORD
            e := d
            d := c
            c := rotated(b, 30)
            b := a
            a := next
        added(state, [a, b, c, d, e])
    return state

fn added(state: list[int64], values: list[int64]) -> None:
    for place in 0..state.len():
        state.set(place, (state.get(place) + values.get(place)) & WORD)

const MD5_CONSTANTS: list[int64] = [
    0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
    0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
    0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
    0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
    0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
    0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
    0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
    0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391,
]
const MD5_TURNS: list[int64] = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21]

pure fn md5(data: list[byte]) -> list[int64]:
    let blocks = padded(data, false)
    let state: list[int64] = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476]
    for block in 0..blocks.len() // 64:
        let a = state.get(0)
        let b = state.get(1)
        let c = state.get(2)
        let d = state.get(3)
        for place in int64(0)..64:
            let chosen = (b & c) | (~b & d)
            let source = place
            if 16 <= place < 32:
                chosen := (d & b) | (~d & c)
                source := (5 * place + 1) % 16
            else if 32 <= place < 48:
                chosen := b ^ c ^ d
                source := (3 * place + 5) % 16
            else if place >= 48:
                chosen := c ^ (b | (~d & WORD))
                source := (7 * place) % 16
            let word: int64 = 0
            for part in int64(0)..4:
                word := (word << 8) | blocks.get(block * 64 + source * 4 + 3 - part)
            let sum = (a + chosen + MD5_CONSTANTS.get(place) + word) & WORD
            a := d
            d := c
            c := b
            b := (b + rotated(sum, MD5_TURNS.get(place // 16 * 4 + place % 4))) & WORD
        added(state, [a, b, c, d])
    let found: list[int64] = []
    for value in state:
        # MD5 writes the lowest byte first.
        found.append((value & 0xff) << 24 | (value & 0xff00) << 8 | (value >> 8) & 0xff00 | value >> 24)
    return found
