module std.json

import std.encoding as encoding

# Both start at 1, and the column counts characters. An error of `dump` has 0 in both.
export record JsonError:
    message: string
    line: int64
    column: int64

# Values inside each other, so that a hostile text cannot use up the stack. `dump` has the limit of `parse`.
const MAX_DEPTH: int32 = 128

# A document that is an object.
export pure fn parse(text: string) -> Result[map[string, Json], JsonError]:
    let reader = read(text)
    reader.skip_space()
    if reader.next() != b'{':
        return Err(reader.expected('\'{\''))
    let fields = try reader.fields()
    try reader.finish()
    return Ok(fields)

# A document of any form.
export pure fn parse_value(text: string) -> Result[Json, JsonError]:
    let reader = read(text)
    reader.skip_space()
    let value = try reader.value('a value')
    try reader.finish()
    return Ok(value)

fn read(text: string) -> Reader:
    let data = encoding.utf8(text)
    data.append(byte(0))
    return Reader(data)

# Each method leaves `at` behind what it read.
class Reader:
    # The text and a 0, which ends every loop. A 0 in the text is an error there, as any other wrong character.
    data: list[byte]
    at: int64 = 0
    depth: int32 = 0
    # The bytes of one text or number. One list serves for all of them.
    piece: list[byte] = []

    fn new(data: list[byte]):
        self.data = data

    fn next(self) -> byte:
        return self.data.get(self.at)

    fn ended(self, at: int64) -> bool:
        return at == self.data.len() - 1

    fn skip_space(self) -> None:
        let data = self.data
        let at = self.at
        let next = data.get(at)
        loop next == b' ' or next == b'\n' or next == b'\r' or next == b'\t':
            at += 1
            next := data.get(at)
        self.at := at

    fn finish(self) -> Result[None, JsonError]:
        self.skip_space()
        if not self.ended(self.at):
            return Err(self.expected('the end of the text'))
        return Ok(None)

    # `wanted` is what the message names when there is no value.
    fn value(self, wanted: string) -> Result[Json, JsonError]:
        let next = self.next()
        if next == b'"':
            return Ok(try self.text())
        if next == b'-' or is_digit(next):
            return self.number()
        if next == b'{':
            return Ok(try self.fields())
        if next == b'[':
            return Ok(try self.items())
        let word = self.word()
        if word != 'true' and word != 'false' and word != 'null':
            return Err(self.expected(wanted))
        self.at += word.len()
        if word == 'null':
            return Ok(None)
        return Ok(word == 'true')

    fn open(self) -> Result[None, JsonError]:
        if self.depth == MAX_DEPTH:
            return Err(self.problem(self.at, `more than {MAX_DEPTH} values inside each other`))
        self.depth += 1
        self.at += 1
        self.skip_space()
        return Ok(None)

    fn items(self) -> Result[list[Json], JsonError]:
        try self.open()
        let found: list[Json] = []
        let wanted = 'a value or \']\''
        if self.next() != b']':
            loop true:
                found.append(try self.value(wanted))
                self.skip_space()
                let next = self.next()
                if next == b']':
                    break
                if next != b',':
                    return Err(self.expected('\',\' or \']\''))
                self.at += 1
                self.skip_space()
                wanted := 'a value'
        self.at += 1
        self.depth -= 1
        return Ok(found)

    fn fields(self) -> Result[map[string, Json], JsonError]:
        try self.open()
        let found: map[string, Json] = {}
        let wanted = 'a text or \'}\''
        if self.next() != b'}':
            loop true:
                let start = self.at
                if self.next() != b'"':
                    return Err(self.expected(wanted))
                let key = try self.text()
                if key in found:
                    return Err(self.problem(start, `the key {quoted(key)} is there twice`))
                self.skip_space()
                if self.next() != b':':
                    return Err(self.expected('\':\''))
                self.at += 1
                self.skip_space()
                found.set(key, try self.value('a value'))
                self.skip_space()
                let next = self.next()
                if next == b'}':
                    break
                if next != b',':
                    return Err(self.expected('\',\' or \'}\''))
                self.at += 1
                self.skip_space()
                wanted := 'a text'
        self.at += 1
        self.depth -= 1
        return Ok(found)

    # The characters from the quote at `at` to the one that ends the text
    fn text(self) -> Result[string, JsonError]:
        let data = self.data
        let start = self.at
        let at = start + 1
        let end = data.len() - 1
        let found = self.piece
        found.clear()
        loop at < end:
            let next = data.get(at)
            if next == b'"':
                self.at := at + 1
                return Ok(encoding.from_utf8_lossy(found))
            if next < b' ':
                return Err(self.problem(at, `a text cannot have {self.described(at)}, only its escape`))
            if next == b'\\':
                at := try self.escape(at, found)
            else:
                found.append(next)
                at += 1
        return Err(self.problem(start, 'a text that does not end'))

    # Adds the character of the escape at `at`. Returns the place behind it.
    fn escape(self, at: int64, found: list[byte]) -> Result[int64, JsonError]:
        let data = self.data
        let kind = data.get(at + 1)
        if kind == b'u':
            return self.unicode(at, found)
        let meant = match kind:
            b'n' => b'\n'
            b't' => b'\t'
            b'r' => b'\r'
            b'b' => b'\x08'
            b'f' => b'\x0c'
            b'"' => kind
            b'\\' => kind
            b'/' => kind
            _ => byte(0)
        if meant == byte(0):
            return Err(self.problem(at, `a text cannot have a backslash before {self.described(at + 1)}`))
        found.append(meant)
        return Ok(at + 2)

    fn unicode(self, at: int64, found: list[byte]) -> Result[int64, JsonError]:
        let data = self.data
        let code = try self.hexadecimal(at)
        let end = at + 6
        if code >= 0xd800 and code < 0xe000:
            # Two escapes make one character: the first half, and then the second one.
            let paired = code < 0xdc00 and data.get(end) == b'\\' and data.get(end + 1) == b'u'
            let second = paired ? try self.hexadecimal(end) : 0
            if second < 0xdc00 or second >= 0xe000:
                return Err(self.problem(at, 'half of a pair of \\u escapes, which is no character'))
            code := 0x10000 + ((code - 0xd800) << 10) + (second - 0xdc00)
            end += 6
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
        return Ok(end)

    # The four digits of the \u at `at`
    fn hexadecimal(self, at: int64) -> Result[int32, JsonError]:
        let data = self.data
        let code = 0
        for place in at + 2..at + 6:
            let digit = data.get(place)
            if is_digit(digit):
                code := code * 16 + (digit - b'0')
            else if (digit >= b'a' and digit <= b'f') or (digit >= b'A' and digit <= b'F'):
                code := code * 16 + ((digit | 0x20) - b'a' + 10)
            else:
                # A quote ends the text here, and does not start one.
                let got = digit == b'"' ? 'a double quote' : self.described(place)
                return Err(self.problem(place, `expected 4 hexadecimal digits after \\u but got {got}`))
        return Ok(code)

    fn number(self) -> Result[Json, JsonError]:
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
    fn float(self, start: int64, point: int64, whole: int64, exact: bool) -> Result[float64, JsonError]:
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
    fn beyond(self, start: int64, point: int64, power: int64) -> Result[float64, JsonError]:
        let data = self.data
        let first = start
        loop data.get(first) < b'1' or data.get(first) > b'9':
            first += 1
        if point - first + power > 0:
            return Err(self.problem(start, 'a float64 cannot hold this number'))
        return Ok(data.get(start) == b'-' ? -0.0 : 0.0)

    fn word(self) -> string:
        let data = self.data
        let found = self.piece
        found.clear()
        let at = self.at
        loop is_letter(data.get(at)):
            found.append(data.get(at))
            at += 1
        return encoding.from_utf8_lossy(found)

    fn expected(self, wanted: string) -> JsonError:
        return self.expected_at(self.at, wanted)

    fn expected_at(self, at: int64, wanted: string) -> JsonError:
        return self.problem(at, `expected {wanted} but got {self.described(at)}`)

    fn problem(self, at: int64, what: string) -> JsonError:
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
        return JsonError { message: `line {line}, column {column}: {what}`, line: line, column: column }

    # What a message calls the thing at `at`
    fn described(self, at: int64) -> string:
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

fn is_digit(value: byte) -> bool:
    return value >= b'0' and value <= b'9'

fn is_letter(value: byte) -> bool:
    return (value >= b'a' and value <= b'z') or (value >= b'A' and value <= b'Z')

fn hex_digit(value: int32) -> byte:
    return byte(value < 10 ? value + b'0' : value - 10 + b'A')

# `indent` is the number of spaces that each level adds. With 0, everything is on one line and without spaces.
export pure fn dump(value: Json, indent: int32 = 0) -> Result[string, JsonError]:
    requires indent >= 0
    let writer = Writer(indent)
    try writer.value(value, 0)
    return Ok(''.join(writer.parts))

class Writer:
    indent: int32
    pub parts: list[string] = []

    fn new(indent: int32):
        self.indent = indent

    fn value(self, value: Json, level: int32) -> Result[None, JsonError]:
        match value:
            None => self.parts.append('null')
            flag: bool => self.parts.append(flag ? 'true' : 'false')
            number: int64 => self.parts.append(string(number))
            number: float64 => self.parts.append(try float_text(number))
            text: string => self.parts.append(quoted(text))
            items: list[Json] => try self.items(items, level)
            fields: map[string, Json] => try self.fields(fields, level)
        return Ok(None)

    # Counts a new level.
    fn open(self, level: int32) -> Result[int32, JsonError]:
        if level == MAX_DEPTH:
            return Err(no_place(`more than {MAX_DEPTH} values inside each other`))
        return Ok(level + 1)

    fn new_line(self, level: int32) -> None:
        if self.indent > 0:
            self.parts.append('\n')
            for _ in 0..level * self.indent:
                self.parts.append(' ')

    fn items(self, items: list[Json], level: int32) -> Result[None, JsonError]:
        let inside = try self.open(level)
        self.parts.append('[')
        let first = true
        for item in items:
            if not first:
                self.parts.append(',')
            first := false
            self.new_line(inside)
            try self.value(item, inside)
        if not first:
            self.new_line(level)
        self.parts.append(']')
        return Ok(None)

    fn fields(self, fields: map[string, Json], level: int32) -> Result[None, JsonError]:
        let inside = try self.open(level)
        self.parts.append('{')
        let keys = fields.keys()
        let values = fields.values()
        for index in 0..keys.len():
            if index > 0:
                self.parts.append(',')
            self.new_line(inside)
            self.parts.append(quoted(keys.get(index)))
            self.parts.append(self.indent > 0 ? ': ' : ':')
            try self.value(values.get(index), inside)
        if keys.len() > 0:
            self.new_line(level)
        self.parts.append('}')
        return Ok(None)

# An error that comes from a value and not from a text
fn no_place(message: string) -> JsonError:
    return JsonError { message: message, line: 0, column: 0 }

# The shortest text that reads back to the same value, and to a float64 again
fn float_text(value: float64) -> Result[string, JsonError]:
    if value != value:
        return Err(no_place('NaN has no JSON form'))
    if value - value != 0.0:
        return Err(no_place('infinity has no JSON form'))
    let text = string(value)
    return Ok(text.contains('.') or text.contains('e') ? text : `{text}.0`)

fn quoted(text: string) -> string:
    let data = encoding.utf8(text)
    let plain = true
    for next in data:
        if next < b' ' or next == b'"' or next == b'\\':
            plain := false
            break
    if plain:
        return `"{text}"`
    let found: list[byte] = [b'"']
    for next in data:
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
    return encoding.from_utf8_lossy(found)
