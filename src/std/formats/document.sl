module std.formats.document

import std.formats.encoding as encoding

# What std.formats.json and std.formats.toml share: a place in a text, its characters and numbers, and how both write
# them. And how these, std.data.sqlite, and std.system.settings read an enum. It has no page in the guide, because a
# program needs only those modules.

# Values inside each other, so that a hostile text cannot use up the stack. `dump` has the limit of `parse`.
export const MAX_DEPTH: int32 = 128

# The place in the text, or 0 and 0 for a value that no text has. Each module gives its own error for this one.
export record TextError:
    message: string
    line: int64 = 0
    column: int64 = 0

# Each method leaves `at` behind what it read.
export class Cursor:
    # The text and a 0, which ends every loop. A 0 in the text is an error there, as any other wrong character.
    pub data: list[byte] = []
    pub at: int64 = 0
    pub depth: int32 = 0
    # The bytes of one text or number. One list serves for all of them.
    pub piece: list[byte] = []

    fn new(self, text: string):
        let data = encoding.utf8(text)
        data.append(byte(0))
        self.data := data

    pub fn next(self) -> byte:
        return self.data.get(self.at)

    pub fn ended(self, at: int64) -> bool:
        return at == self.data.len() - 1

    # Adds a character to the bytes of a text.
    pub fn add_character(self, code: int32, found: list[byte]) -> None:
        if code < 0x80:
            found.append(byte(code))
        else if code < 0x800:
            found.append(byte(0xc0 | (code >> 6)))
            found.append(byte(0x80 | (code & 0x3f)))
        else:
            if code < 0x10000:
                found.append(byte(0xe0 | (code >> 12)))
            else:
                found.append(byte(0xf0 | (code >> 18)))
                found.append(byte(0x80 | ((code >> 12) & 0x3f)))
            found.append(byte(0x80 | ((code >> 6) & 0x3f)))
            found.append(byte(0x80 | (code & 0x3f)))

    # The digits of the \u or \U at `at`
    pub fn hexadecimal(self, at: int64, count: int64 = 4) -> Result[int64, TextError]:
        let data = self.data
        let code: int64 = 0
        for place in at + 2..at + 2 + count:
            let digit = data.get(place)
            if not is_hexadecimal(digit):
                # A quote ends the text here, and does not start one.
                let got = digit == b'"' ? 'a double quote' : self.described(place)
                let name = count == 4 ? '\\u' : '\\U'
                return Err(self.problem(place, `expected {count} hexadecimal digits after {name} but got {got}`))
            code := code * 16 + int64(is_digit(digit) ? digit - b'0' : (digit | 0x20) - b'a' + 10)
        return Ok(code)

    pub fn number(self) -> Result[Union[int64, float64], TextError]:
        let data = self.data
        let start = self.at
        let negative = data.get(start) == b'-'
        let first = negative ? start + 1 : start
        # The digits as one negative number, because an int64 has one more of those. `fits` is false when it cannot
        # hold them.
        let digits: int64 = 0
        let fits = true
        let at = first
        loop is_digit(data.get(at)):
            fits := fits and digits >= -922337203685477580
            if fits:
                let last = int64(data.get(at) - b'0')
                fits := digits > -922337203685477580 or last <= 8
                if fits:
                    digits := digits * 10 - last
            at += 1
        if at == first:
            return Err(self.expected_at(at, 'a digit'))
        if at > first + 1 and data.get(first) == b'0':
            return Err(self.problem(first, 'a number cannot start with 0 and another digit'))
        let point = at
        let next = data.get(at)
        if next != b'.' and next != b'e' and next != b'E':
            self.at := at
            if not fits or (not negative and digits < -9223372036854775807):
                return Err(self.problem(start, 'an int64 cannot hold this number'))
            return Ok(negative ? digits : -digits)
        return Ok(try self.float(start, point, digits, fits and digits > -9007199254740992))

    # The rest of a number with a fraction or an exponent, which begins at `point`. `exact` says that a float64 can hold
    # the digits before it.
    pub fn float(self, start: int64, point: int64, whole: int64, exact: bool) -> Result[float64, TextError]:
        let data = self.data
        let at = point
        let digits = whole
        let short = exact
        let scale: int64 = 0
        let power: int64 = 0
        if data.get(at) == b'.':
            at += 1
            loop is_digit(data.get(at)):
                short := short and digits > -900719925474099
                if short:
                    digits := digits * 10 - int64(data.get(at) - b'0')
                at += 1
            scale := point + 1 - at
            if scale == 0:
                return Err(self.expected_at(at, 'a digit'))
        if data.get(at) == b'e' or data.get(at) == b'E':
            at += 1
            let sign = data.get(at)
            if sign == b'-' or sign == b'+':
                at += 1
            let first = at
            loop is_digit(data.get(at)):
                # No text is so long that its digits make up for more than this.
                if power < 1000000000000000:
                    power := power * 10 + int64(data.get(at) - b'0')
                at += 1
            if at == first:
                return Err(self.expected_at(at, 'a digit'))
            power := sign == b'-' ? -power : power
            scale += power
        self.at := at
        if short and scale >= -22 and scale <= 22:
            # Both parts are exact, so one operation gives the nearest float64.
            let value = float64(-digits)
            let ten: float64 = 1.0
            for _ in 0..(scale < 0 ? -scale : scale):
                ten *= 10.0
            value := scale < 0 ? value / ten : value * ten
            return Ok(data.get(start) == b'-' ? -value : value)
        let written = self.piece
        written.clear()
        for place in start..at:
            written.append(data.get(place))
        return match float64.parse(encoding.from_utf8_lossy(written)):
            Ok(value) => Ok(value)
            Err(_) => self.beyond(start, point, power)

    # A number that float64.parse refuses is over the largest float64, or so small that the nearest one is 0.
    pub fn beyond(self, start: int64, point: int64, power: int64) -> Result[float64, TextError]:
        let data = self.data
        let first = start
        loop data.get(first) < b'1' or data.get(first) > b'9':
            first += 1
        if point - first + power > 0:
            return Err(self.problem(start, 'a float64 cannot hold this number'))
        return Ok(data.get(start) == b'-' ? -0.0 : 0.0)

    pub fn word(self) -> string:
        let data = self.data
        let found = self.piece
        found.clear()
        let at = self.at
        loop is_letter(data.get(at)):
            found.append(data.get(at))
            at += 1
        return encoding.from_utf8_lossy(found)

    pub fn expected(self, wanted: string) -> TextError:
        return self.expected_at(self.at, wanted)

    pub fn expected_at(self, at: int64, wanted: string) -> TextError:
        return self.problem(at, `expected {wanted} but got {self.described(at)}`)

    pub fn problem(self, at: int64, what: string) -> TextError:
        let data = self.data
        let line: int64 = 1
        let column: int64 = 1
        for place in 0..at:
            let next = data.get(place)
            if next == b'\n':
                line += 1
                column := 1
            else if next < b'\x80' or next >= b'\xc0':
                # The other bytes continue a character.
                column += 1
        return TextError { message: `line {line}, column {column}: {what}`, line: line, column: column }

    # What a message calls the thing at `at`
    pub fn described(self, at: int64) -> string:
        let data = self.data
        if self.ended(at):
            return 'the end of the text'
        let next = data.get(at)
        if next == b'"':
            return 'a text'
        if next == b'-' or is_digit(next):
            return 'a number'
        let shown: list[byte] = [next]
        let end = at + 1
        # The rest of a word, or of a character
        loop is_letter(next) and shown.len() < 20 and is_letter(data.get(end)):
            shown.append(data.get(end))
            end += 1
        loop next >= b'\x80' and data.get(end) >= b'\x80' and data.get(end) < b'\xc0':
            shown.append(data.get(end))
            end += 1
        let text = encoding.from_utf8_lossy(shown)
        if text == '\u{feff}':
            return 'a byte order mark'
        if next < b' ' or next == b'\x7f':
            return `U+00{encoding.from_utf8_lossy([hex_digit(next >> 4), hex_digit(next & 15)])}`
        return next == b'\'' ? 'a single quote' : `'{text}'`

export fn is_digit(value: byte) -> bool:
    return value >= b'0' and value <= b'9'

export fn is_hexadecimal(value: byte) -> bool:
    return is_digit(value) or (value >= b'a' and value <= b'f') or (value >= b'A' and value <= b'F')

export fn is_letter(value: byte) -> bool:
    return (value >= b'a' and value <= b'z') or (value >= b'A' and value <= b'Z')

export fn hex_digit(value: int32) -> byte:
    return byte(value < 10 ? value + b'0' : value - 10 + b'A')

# The shortest text that reads back to the same value, and to a float64 again
export fn float_text(value: float64) -> Result[string, TextError]:
    if value != value:
        return Err(TextError { message: 'NaN has no JSON form' })
    if value - value != 0.0:
        return Err(TextError { message: 'infinity has no JSON form' })
    let text = string(value)
    return Ok(text.contains('.') or text.contains('e') ? text : `{text}.0`)

# Whether the text stands between quotes as it is. It needs no copy of the bytes.
export pure fn is_plain(text: string) -> bool:
    for letter in text:
        if letter < c' ' or letter == c'"' or letter == c'\\':
            return false
    return true

export fn quoted(text: string) -> string:
    if is_plain(text):
        return `"{text}"`
    let found: list[byte] = []
    add_quoted(text, found)
    return encoding.from_utf8_lossy(found)

# Adds the text between quotes to the bytes, with its escapes.
export fn add_quoted(text: string, found: list[byte]) -> None:
    found.append(b'"')
    for next in encoding.utf8(text):
        let letter = match next:
            b'"' => next
            b'\\' => next
            b'\n' => b'n'
            b'\r' => b'r'
            b'\t' => b't'
            b'\x08' => b'b'
            b'\x0c' => b'f'
            _ => byte(0)
        if letter != byte(0):
            found.append(b'\\')
            found.append(letter)
        else if next < b' ':
            for part in encoding.utf8('\\u00'):
                found.append(part)
            found.append(hex_digit(next >> 4))
            found.append(hex_digit(next & 15))
        else:
            found.append(next)
    found.append(b'"')

# The variant with this name of an enum whose variants have no fields
export fn variant_named[T](name: string) -> Option[T]:
    let place: int64 = 0
    loop true:
        let found = variant_at[T](place)
        if found is None or string(found) == name:
            return found
        place += 1

# `one of 'Info', 'Debug'`, for a message
export fn variant_names[T]() -> string:
    let names: list[string] = []
    loop true:
        let found = variant_at[T](names.len())
        if found is None:
            return `one of {', '.join(names)}`
        names.append(`'{found}'`)
