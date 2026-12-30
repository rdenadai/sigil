module std.formats.json

import std.formats.encoding as encoding
from std.formats.document import MAX_DEPTH, Cursor, TextError, float_text, is_digit, is_plain, quoted, variant_named
from std.formats.document import add_quoted, variant_names
from std.language.refinement import RefinementError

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

# A document that is an object.
export pure fn parse(text: string) -> Result[map[string, Json], JsonError]:
    return placed(Reader(text).whole_map())

# A document of any form.
export pure fn parse_value(text: string) -> Result[Json, JsonError]:
    return placed(Reader(text).document())

# A document as a value of a type, such as a record with `@derive(FromJson)`.
export fn parse_as[T: FromJson](text: string) -> Result[T, JsonError]:
    return T.from_json(try parse_value(text))

fn placed[T](found: Result[T, TextError]) -> Result[T, JsonError]:
    return match found:
        Ok(value) => Ok(value)
        Err(error) => Err(JsonError { message: error.message, line: error.line, column: error.column })

# Each method leaves `at` behind what it read.
class Reader(Cursor):
    fn new(text: string):
        super(text)

    pub fn whole_map(self) -> Result[map[string, Json], TextError]:
        self.skip_space()
        if self.next() != b'{':
            return Err(self.expected('\'{\''))
        let fields = try self.fields()
        try self.finish()
        return Ok(fields)

    pub fn document(self) -> Result[Json, TextError]:
        self.skip_space()
        let value = try self.value('a value')
        try self.finish()
        return Ok(value)

    fn skip_space(self) -> None:
        let data = self.data
        let at = self.at
        let next = data.get(at)
        loop next == b' ' or next == b'\n' or next == b'\r' or next == b'\t':
            at += 1
            next := data.get(at)
        self.at := at

    fn finish(self) -> Result[None, TextError]:
        self.skip_space()
        if not self.ended(self.at):
            return Err(self.expected('the end of the text'))
        return Ok(None)

    # `wanted` is what the message names when there is no value.
    fn value(self, wanted: string) -> Result[Json, TextError]:
        let next = self.next()
        if next == b'"':
            return Ok(try self.text())
        if next == b'-' or is_digit(next):
            return Ok(try self.number())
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

    fn open(self) -> Result[None, TextError]:
        if self.depth == MAX_DEPTH:
            return Err(self.problem(self.at, `more than {MAX_DEPTH} values inside each other`))
        self.depth += 1
        self.at += 1
        self.skip_space()
        return Ok(None)

    fn items(self) -> Result[list[Json], TextError]:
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

    fn fields(self) -> Result[map[string, Json], TextError]:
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
    fn text(self) -> Result[string, TextError]:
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
    fn escape(self, at: int64, found: list[byte]) -> Result[int64, TextError]:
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

    fn unicode(self, at: int64, found: list[byte]) -> Result[int64, TextError]:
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
        self.add_character(int32(code), found)
        return Ok(end)

# `indent` is the number of spaces that each level adds. With 0, everything is on one line and without spaces.
export fn dump[T: ToJson](value: T, indent: int32 = 0) -> Result[string, JsonError]:
    requires indent >= 0
    let writer = Writer(indent)
    try placed(writer.value(value.to_json(), 0))
    return Ok(''.join(writer.parts))

class Writer:
    indent: int32
    pub parts: list[string] = []
    # The bytes of a text with escapes. One list serves for all of them.
    escaped: Option[list[byte]] = None

    fn new(indent: int32):
        self.indent = indent

    fn value(self, value: Json, level: int32) -> Result[None, TextError]:
        match value:
            None => self.parts.append('null')
            flag: bool => self.parts.append(flag ? 'true' : 'false')
            number: int64 => self.parts.append(string(number))
            number: float64 => self.parts.append(try float_text(number))
            text: string => self.text(text)
            items: list[Json] => try self.items(items, level)
            fields: map[string, Json] => try self.fields(fields, level)
        return Ok(None)

    # Most texts need no escape, and then their parts need no new text.
    fn text(self, value: string) -> None:
        if is_plain(value):
            self.parts.append('"')
            self.parts.append(value)
            self.parts.append('"')
        else:
            let found = self.escaped ?? []
            self.escaped := found
            found.clear()
            add_quoted(value, found)
            self.parts.append(encoding.from_utf8_lossy(found))

    # Counts a new level.
    fn open(self, level: int32) -> Result[int32, TextError]:
        if level == MAX_DEPTH:
            return Err(TextError { message: `more than {MAX_DEPTH} values inside each other` })
        return Ok(level + 1)

    fn new_line(self, level: int32) -> None:
        if self.indent > 0:
            self.parts.append('\n')
            for _ in 0..level * self.indent:
                self.parts.append(' ')

    fn items(self, items: list[Json], level: int32) -> Result[None, TextError]:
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

    fn fields(self, fields: map[string, Json], level: int32) -> Result[None, TextError]:
        let inside = try self.open(level)
        self.parts.append('{')
        let first = true
        for name, item in fields:
            if not first:
                self.parts.append(',')
            first := false
            self.new_line(inside)
            self.text(name)
            self.parts.append(self.indent > 0 ? ': ' : ':')
            try self.value(item, inside)
        if not first:
            self.new_line(level)
        self.parts.append('}')
        return Ok(None)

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

fn none_from_json(value: Json) -> Result[None, JsonError]:
    return value is None ? Ok(None) : Err(unfit('null', value))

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

# An enum whose variants have no fields is the name of its variant.
fn enum_from_json[T](value: Json) -> Result[T, JsonError]:
    let found: Option[T] = match value:
        text: string => variant_named[T](text)
        _ => None
    return match found:
        None => Err(unfit(variant_names[T](), value))
        variant: T => Ok(variant)

fn enum_to_json[T](value: T) -> Json:
    return string(value)

fn none_to_json(value: None) -> Json:
    return None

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
    for name in entries:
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
    for name, item in value:
        found.set(name, item.to_json())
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
    for name in entries:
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
