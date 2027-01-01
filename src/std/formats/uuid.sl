module std.formats.uuid

import std.formats.encoding as encoding
import std.files.digest as digest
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
    let bytes = digest.old_sha1(named(namespace, name))
    return versioned((joined(bytes, 0, 4) << 32) | joined(bytes, 4, 4), (joined(bytes, 8, 4) << 32) | joined(bytes, 12, 4), 5)

# As `v5`, for systems that already use this version
export pure fn v3(namespace: Uuid, name: string) -> Uuid:
    let bytes = digest.old_md5(named(namespace, name))
    return versioned((joined(bytes, 0, 4) << 32) | joined(bytes, 4, 4), (joined(bytes, 8, 4) << 32) | joined(bytes, 12, 4), 3)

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
    let found: list[byte] = []
    let high: int64 = -1
    for value in encoding.utf8(id):
        if value == b'-':
            continue
        let lower = value >= b'A' and value <= b'F' ? byte(value | 0x20) : value
        let digit = lower <= b'9' ? int64(lower - b'0') : int64(lower - b'a' + 10)
        if high < 0:
            high := digit
        else:
            found.append(byte((high << 4) | digit))
            high := -1
    return found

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

