module std.json

import std.encoding as encoding
from std.refinement import RefinementError

# The place in the text: both numbers start at 1, and the column counts characters. An error that is about a value has 0
# in both, and `path` names the value inside the document: `address.city` or `tags[2]`. The message begins with either.
export record JsonError:
    message: string
    line: int64 = 0
    column: int64 = 0
    path: string = ''

# A type with a value for some documents. The message of the error needs no path: the types around it add theirs.
export protocol FromJson:
    static fn from_json(value: Json) -> Result[Self, JsonError]

export protocol ToJson:
    fn to_json(self) -> Json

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

# A document as a value of a type, such as a record with `@derive(FromJson)`.
export fn parse_as[T: FromJson](text: string) -> Result[T, JsonError]:
    return T.from_json(try parse_value(text))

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
export fn dump[T: ToJson](value: T, indent: int32 = 0) -> Result[string, JsonError]:
    requires indent >= 0
    let writer = Writer(indent)
    try writer.value(value.to_json(), 0)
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
            return Err(problem(`more than {MAX_DEPTH} values inside each other`))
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

# The shortest text that reads back to the same value, and to a float64 again
fn float_text(value: float64) -> Result[string, JsonError]:
    if value != value:
        return Err(problem('NaN has no JSON form'))
    if value - value != 0.0:
        return Err(problem('infinity has no JSON form'))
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

# What follows turns a Json into a value of another type, and back. `src/analyzer/json_methods/` has the function of
# each type, and the functions that `@derive` writes for a record call the rest.

fn problem(message: string) -> JsonError:
    return JsonError { message: message }

fn unfit(wanted: string, value: Json) -> JsonError:
    let got = match value:
        None => 'null'
        flag: bool => string(flag)
        number: int64 => string(number)
        number: float64 => match float_text(number):
            Ok(text) => text
            Err(_) => string(number)
        _: string => 'a text'
        _: list[Json] => 'an array'
        _: map[string, Json] => 'an object'
    return problem(`expected {wanted} but got {got}`)

# What a part of a value gives, with an error seen from the whole: `step` is a name, or an index in brackets.
fn inside[T](step: string, found: Result[T, JsonError]) -> Result[T, JsonError]:
    return match found:
        Ok(value) => Ok(value)
        Err(error) => Err(further(step, error))

fn further(step: string, error: JsonError) -> JsonError:
    let path = error.path == '' or error.path.starts_with('[') ? `{step}{error.path}` : `{step}.{error.path}`
    let what = error.message
    if error.path != '':
        # The message begins with the path so far.
        let parts = what.split(`{error.path}: `)
        parts.remove(0)
        what := `{error.path}: `.join(parts)
    return JsonError { message: `{path}: {what}`, line: error.line, column: error.column, path: path }

# `T.from_json` as a function.
fn converted[T: FromJson](value: Json) -> Result[T, JsonError]:
    return T.from_json(value)

fn json_from_json(value: Json) -> Result[Json, JsonError]:
    return Ok(value)

fn bool_from_json(value: Json) -> Result[bool, JsonError]:
    return match value:
        flag: bool => Ok(flag)
        _ => Err(unfit('true or false', value))

fn string_from_json(value: Json) -> Result[string, JsonError]:
    return match value:
        text: string => Ok(text)
        _ => Err(unfit('a text', value))

fn int64_from_json(value: Json) -> Result[int64, JsonError]:
    return match value:
        number: int64 => Ok(number)
        _ => Err(unfit('an integer', value))

fn whole(value: Json, low: int64, high: int64, name: string) -> Result[int64, JsonError]:
    let number = try int64_from_json(value)
    return number < low or number > high ? Err(problem(`{name} cannot hold {number}`)) : Ok(number)

fn byte_from_json(value: Json) -> Result[byte, JsonError]:
    return Ok(byte(try whole(value, 0, 255, 'a byte')))

fn int8_from_json(value: Json) -> Result[int8, JsonError]:
    return Ok(int8(try whole(value, -128, 127, 'an int8')))

fn int32_from_json(value: Json) -> Result[int32, JsonError]:
    return Ok(int32(try whole(value, -2147483648, 2147483647, 'an int32')))

fn float64_from_json(value: Json) -> Result[float64, JsonError]:
    return match value:
        real: float64 => Ok(real)
        number: int64 => Ok(float64(number))
        _ => Err(unfit('a number', value))

fn float32_from_json(value: Json) -> Result[float32, JsonError]:
    let real = try float64_from_json(value)
    let number = float32(real)
    let lost = number - number != 0.0 and real - real == 0.0
    return lost ? Err(problem(`a float32 cannot hold {real}`)) : Ok(number)

fn bool_to_json(value: bool) -> Json:
    return value

fn string_to_json(value: string) -> Json:
    return value

fn byte_to_json(value: byte) -> Json:
    return int64(value)

fn int8_to_json(value: int8) -> Json:
    return int64(value)

fn int32_to_json(value: int32) -> Json:
    return int64(value)

fn int64_to_json(value: int64) -> Json:
    return value

fn float32_to_json(value: float32) -> Json:
    return float64(value)

fn float64_to_json(value: float64) -> Json:
    return value

fn json_to_json(value: Json) -> Json:
    return value

fn option_from_json[T: FromJson](value: Json) -> Result[Option[T], JsonError]:
    if value is None:
        return Ok(None)
    return Ok(try T.from_json(value))

fn list_from_json[T: FromJson](value: Json) -> Result[list[T], JsonError]:
    let found: list[T] = []
    for item in try items_of(value):
        found.append(try inside(`[{found.len()}]`, T.from_json(item)))
    return Ok(found)

fn map_from_json[T: FromJson](value: Json) -> Result[map[string, T], JsonError]:
    let entries = try fields_of(value)
    let found: map[string, T] = {}
    for name in entries.keys():
        found.set(name, try field[T](entries, name))
    return Ok(found)

fn option_to_json[T: ToJson](value: Option[T]) -> Json:
    return match value:
        None => None
        inner: T => inner.to_json()

fn list_to_json[T: ToJson](value: list[T]) -> Json:
    let found: list[Json] = []
    for item in value:
        found.append(item.to_json())
    return found

fn map_to_json[T: ToJson](value: map[string, T]) -> Json:
    let found: map[string, Json] = {}
    let items = value.values()
    let index: int64 = 0
    for name in value.keys():
        found.set(name, items.get(index).to_json())
        index += 1
    return found

# The functions with `read` serve a type with a refinement inside too, which a type parameter would lose.

fn read_option[T](value: Json, read: Callable[Json, Result[T, JsonError]] & {}) -> Result[Option[T], JsonError]:
    if value is None:
        return Ok(None)
    return Ok(try read(value))

fn read_items[T](value: Json, read: Callable[Json, Result[T, JsonError]] & {}) -> Result[list[T], JsonError]:
    let found: list[T] = []
    for item in try items_of(value):
        found.append(try inside(`[{found.len()}]`, read(item)))
    return Ok(found)

fn read_entries[T](value: Json, read: Callable[Json, Result[T, JsonError]] & {}) -> Result[map[string, T], JsonError]:
    let entries = try fields_of(value)
    let found: map[string, T] = {}
    for name in entries.keys():
        found.set(name, try read_field(entries, name, read))
    return Ok(found)

fn items_of(value: Json) -> Result[list[Json], JsonError]:
    return match value:
        items: list[Json] => Ok(items)
        _ => Err(unfit('an array', value))

fn fields_of(value: Json) -> Result[map[string, Json], JsonError]:
    return match value:
        fields: map[string, Json] => Ok(fields)
        _ => Err(unfit('an object', value))

# A field that is missing reads as null, which an Option takes.
fn field[T: FromJson](fields: map[string, Json], name: string) -> Result[T, JsonError]:
    return field_result(name, name in fields, T.from_json(fields.get(name)))

fn read_field[T](
    fields: map[string, Json], name: string, read: Callable[Json, Result[T, JsonError]] & {}
) -> Result[T, JsonError]:
    return field_result(name, name in fields, read(fields.get(name)))

fn field_result[T](name: string, given: bool, found: Result[T, JsonError]) -> Result[T, JsonError]:
    return match found:
        Ok(made) => Ok(made)
        Err(error) => Err(further(name, given ? error : problem('the field is missing')))

fn checked[T](found: Result[T, RefinementError]) -> Result[T, JsonError]:
    return match found:
        Ok(value) => Ok(value)
        Err(error) => Err(problem(`{error.type_name} {error.message}`))
