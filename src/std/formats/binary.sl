module std.formats.binary

import std.formats.encoding as encoding

# Which byte of a number comes first. `Big`: the one that counts most, as networks write.
export enum Order:
    Big
    Little

# `DoesNotFit`: a number is outside of what its place can hold.
export enum BinaryReason:
    TooShort
    DoesNotFit
    NotText

# `position` is where the value starts. For `NotText` it is the byte that is wrong.
export record BinaryError:
    reason: BinaryReason
    message: string
    position: int64

const LARGEST = 9223372036854775807

# Takes values out of `data`, one after the other. After an error it is where it was.
export class Reader:
    data: list[byte]
    order: Order
    at: int64 = 0

    fn new(data: list[byte], order: Order = Order.Big) -> Reader:
        self.data = data
        self.order = order
        return self

    # A whole number from 0 on, in 1 to 8 bytes
    pub fn uint(self, bytes: int64, order: Option[Order] = None) -> Result[int64, BinaryError]:
        let value = try self.bits('uint', bytes, order)
        if value < 0:
            return Err(misfit(`uint: the number in the 8 bytes is over {LARGEST}`, self.at))
        self.at += bytes
        return Ok(value)

    # A whole number with a sign, in 1 to 8 bytes
    pub fn int(self, bytes: int64, order: Option[Order] = None) -> Result[int64, BinaryError]:
        let value = try self.bits('int', bytes, order)
        self.at += bytes
        # With 8 bytes the bits have the sign already.
        return Ok(bytes < 8 and value >= 1 << (8 * bytes - 1) ? value - (1 << (8 * bytes)) : value)

    # In 4 or 8 bytes
    pub fn float(self, bytes: int64, order: Option[Order] = None) -> Result[float64, BinaryError]:
        if bytes != 4 and bytes != 8:
            return Err(misfit(`float: a number takes 4 or 8 bytes, not {bytes}`, self.at))
        let value = float_of(try self.bits('float', bytes, order), bytes)
        self.at += bytes
        return Ok(value)

    pub fn bytes(self, count: int64) -> Result[list[byte], BinaryError]:
        let found = try self.part('bytes', count)
        self.at += count
        return Ok(found)

    # UTF-8. `count` is in bytes, not in characters.
    pub fn text(self, count: int64) -> Result[string, BinaryError]:
        let found = try text_of(try self.part('text', count), self.at)
        self.at += count
        return Ok(found)

    pub fn skip(self, count: int64) -> Result[None, BinaryError]:
        try self.need('skip', count)
        self.at += count
        return Ok(None)

    # How many bytes come after the position
    pub fn left(self) -> int64:
        return self.data.len() - self.at

    pub fn position(self) -> int64:
        return self.at

    fn need(self, operation: string, count: int64) -> Result[None, BinaryError]:
        if count < 0:
            return Err(misfit(`{operation}: the count {count} is negative`, self.at))
        if count > self.left():
            return Err(BinaryError {
                reason: BinaryReason.TooShort,
                message: `{operation}: expected {counted(count)} at position {self.at} but the data ends after {self.left()}`,
                position: self.at
            })
        return Ok(None)

    fn part(self, operation: string, count: int64) -> Result[list[byte], BinaryError]:
        try self.need(operation, count)
        return Ok(part_of(self.data, self.at, count))

    # The next bytes as the lowest bits of a number
    fn bits(self, operation: string, bytes: int64, order: Option[Order]) -> Result[int64, BinaryError]:
        if bytes < 1 or bytes > 8:
            return Err(misfit(`{operation}: a number takes 1 to 8 bytes, not {bytes}`, self.at))
        try self.need(operation, bytes)
        let big = (order ?? self.order) == Order.Big
        let value: int64 = 0
        for index in 0..bytes:
            value := value << 8 | int64(self.data.get(self.at + (big ? index : bytes - 1 - index)))
        return Ok(value)

# Puts values one after the other. `to_bytes` gives them.
export class Writer:
    data: list[byte] = []
    order: Order

    fn new(order: Order = Order.Big) -> Writer:
        self.order = order
        return self

    # A whole number from 0 on, in 1 to 8 bytes
    pub fn uint(self, value: int64, bytes: int64, order: Option[Order] = None) -> Result[None, BinaryError]:
        try self.fits('uint', value, bytes, false)
        self.put(value, bytes, order)
        return Ok(None)

    # A whole number with a sign, in 1 to 8 bytes
    pub fn int(self, value: int64, bytes: int64, order: Option[Order] = None) -> Result[None, BinaryError]:
        try self.fits('int', value, bytes, true)
        self.put(value, bytes, order)
        return Ok(None)

    # 4 bytes hold about 7 digits, and a number that is too large for them becomes infinity.
    pub fn float(self, value: float64, bytes: int64, order: Option[Order] = None) -> None:
        requires bytes == 4 or bytes == 8
        self.put(float_bits(value, bytes), bytes, order)

    pub fn bytes(self, data: list[byte]) -> None:
        append_bytes(self.data, data, 0, data.len())

    # UTF-8, without its length
    pub fn text(self, value: string) -> None:
        self.bytes(encoding.utf8(value))

    pub fn to_bytes(self) -> list[byte]:
        return part_of(self.data, 0, self.data.len())

    pub fn len(self) -> int64:
        return self.data.len()

    fn put(self, value: int64, bytes: int64, order: Option[Order]) -> None:
        let big = (order ?? self.order) == Order.Big
        for index in 0..bytes:
            self.data.append(byte(value >> (8 * (big ? bytes - 1 - index : index)) & 255))

    fn fits(self, operation: string, value: int64, bytes: int64, signed: bool) -> Result[None, BinaryError]:
        if bytes < 1 or bytes > 8:
            return Err(misfit(`{operation}: a number takes 1 to 8 bytes, not {bytes}`, self.len()))
        # An int64 has 63 bits beside its sign.
        let largest = LARGEST >> (signed or bytes == 8 ? 64 - 8 * bytes : 63 - 8 * bytes)
        let smallest = signed ? -largest - 1 : 0
        if value < smallest or value > largest:
            let message = `{operation}: with bytes={bytes} the value is from {smallest} to {largest}, not {value}`
            return Err(misfit(message, self.len()))
        return Ok(None)

fn counted(bytes: int64) -> string:
    return bytes == 1 ? '1 byte' : `{bytes} bytes`

fn misfit(message: string, position: int64) -> BinaryError:
    return BinaryError { reason: BinaryReason.DoesNotFit, message: message, position: position }

fn text_of(data: list[byte], start: int64) -> Result[string, BinaryError]:
    return match encoding.from_utf8(data):
        Ok(text) => Ok(text)
        Err(error) => Err(not_utf8(start + error.position))

fn not_utf8(position: int64) -> BinaryError:
    let message = `text: the byte at position {position} is not UTF-8`
    return BinaryError { reason: BinaryReason.NotText, message: message, position: position }
