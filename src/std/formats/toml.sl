module std.formats.toml

import std.formats.encoding as encoding
from std.formats.document import MAX_DEPTH, Cursor, TextError, float_text, is_digit, is_hexadecimal, is_letter, quoted
from std.formats.json import FromJson, Json, JsonError, ToJson

# The place in the text: both numbers start at 1, and the column counts characters. An error that is about a value has 0
# in both, and `path` names the value inside the document: `server.port` or `tags[2]`. The message begins with either.
export record TomlError:
    message: string
    line: int64 = 0
    column: int64 = 0
    path: string = ''

export pure fn parse(text: string) -> Result[map[string, Json], TomlError]:
    return match Reader(text).document():
        Ok(fields) => Ok(fields)
        Err(error) => Err(TomlError { message: error.message, line: error.line, column: error.column })

# A document as a value of a type, such as a record with `@derive(FromJson)`.
export fn parse_as[T: FromJson](text: string) -> Result[T, TomlError]:
    let fields: Json = try parse(text)
    return match T.from_json(fields):
        Ok(value) => Ok(value)
        Err(error) => Err(TomlError { message: error.message, path: error.path })

# How a table came to be, which decides what can still be added to it: a table over the one of a header, one of a key
# with dots, one with its own header or in braces, and the last one of a list with `[[name]]`.
const OVER: int32 = 0
const DOTTED: int32 = 1
const DEFINED: int32 = 2
const LISTED: int32 = 3

class Table:
    pub fields: map[string, Json] = {}
    pub level: int32
    pub kind: int32
    # The tables in `fields` that the document can still reach by a name.
    pub parts: map[string, Option[Table]] = {}
    # The list of which this table is the last item, for LISTED.
    pub items: list[Json] = []

    fn new(level: int32, kind: int32):
        self.level = level
        self.kind = kind

# Each method leaves `at` behind what it read.
class Reader(Cursor):
    fn new(text: string):
        super(text.replace('\r\n', '\n'))

    pub fn document(self) -> Result[map[string, Json], TextError]:
        let root = Table(1, DEFINED)
        let table = root
        try self.skip_lines()
        loop not self.ended(self.at):
            if self.next() == b'[':
                table := try self.header(root)
            else:
                try self.pair(table)
            self.skip_spaces()
            try self.skip_comment()
            if self.next() != b'\n' and not self.ended(self.at):
                return Err(self.expected('the end of the line'))
            try self.skip_lines()
        return Ok(root.fields)

    fn skip_spaces(self) -> None:
        loop self.next() == b' ' or self.next() == b'\t':
            self.at += 1

    fn skip_comment(self) -> Result[None, TextError]:
        if self.next() == b'#':
            loop self.next() != b'\n' and not self.ended(self.at):
                if is_control(self.next()):
                    return Err(self.problem(self.at, `a comment cannot have {self.described(self.at)}`))
                self.at += 1
        return Ok(None)

    fn skip_lines(self) -> Result[None, TextError]:
        self.skip_spaces()
        try self.skip_comment()
        loop self.next() == b'\n':
            self.at += 1
            self.skip_spaces()
            try self.skip_comment()
        return Ok(None)

    # `[name]` starts a table, and `[[name]]` the next one of a list.
    fn header(self, root: Table) -> Result[Table, TextError]:
        self.at += 1
        let listed = self.next() == b'['
        if listed:
            self.at += 1
        self.skip_spaces()
        let start = self.at
        let names = try self.names()
        for _ in 0..(listed ? 2 : 1):
            if self.next() != b']':
                return Err(self.expected(listed ? '\']]\'' : '\']\''))
            self.at += 1
        let table = root
        for index in 0..names.len() - 1:
            table := try self.inner(table, names.get(index), OVER, start)
        let name = names.get(names.len() - 1)
        if listed:
            return self.next_item(table, name, start)
        if name in table.parts:
            let found = try self.inner(table, name, OVER, start)
            if found.kind != OVER:
                return Err(self.problem(start, `the table {quoted(name)} is there twice`))
            found.kind := DEFINED
            return Ok(found)
        return self.inner(table, name, DEFINED, start)

    fn next_item(self, table: Table, name: string, start: int64) -> Result[Table, TextError]:
        # The list is a level of its own.
        let made = try self.made(table.level + 2, LISTED, start)
        let last = table.parts.get(name)
        if last is Table:
            if last.kind != LISTED:
                return Err(self.problem(start, `{quoted(name)} is a table already, and no list of tables`))
            made.items := last.items
        else if name in table.fields:
            return Err(self.taken(name, start))
        else:
            table.fields.set(name, made.items)
        made.items.append(made.fields)
        table.parts.set(name, made)
        return Ok(made)

    # The table with a name inside another one, which a header or a key with dots goes through
    fn inner(self, table: Table, name: string, kind: int32, start: int64) -> Result[Table, TextError]:
        let found = table.parts.get(name)
        if found is Table:
            if kind == DOTTED:
                if found.kind >= DEFINED:
                    return Err(self.problem(start, `the table {quoted(name)} has a header, so a key cannot add to it`))
                found.kind := DOTTED
            return Ok(found)
        if name in table.fields:
            return Err(self.taken(name, start))
        let made = try self.made(table.level + 1, kind, start)
        table.fields.set(name, made.fields)
        table.parts.set(name, made)
        return Ok(made)

    fn made(self, level: int32, kind: int32, start: int64) -> Result[Table, TextError]:
        if level > MAX_DEPTH:
            return Err(self.problem(start, `more than {MAX_DEPTH} values inside each other`))
        return Ok(Table(level, kind))

    fn taken(self, name: string, start: int64) -> TextError:
        return self.problem(start, `the key {quoted(name)} has a value already`)

    # `name = value`, also with dots in the name
    fn pair(self, table: Table) -> Result[None, TextError]:
        let start = self.at
        let names = try self.names()
        if self.next() != b'=':
            return Err(self.expected('\'=\''))
        self.at += 1
        self.skip_spaces()
        let target = table
        for index in 0..names.len() - 1:
            target := try self.inner(target, names.get(index), DOTTED, start)
        let name = names.get(names.len() - 1)
        if name in target.fields:
            return Err(self.taken(name, start))
        let depth = self.depth
        self.depth := target.level
        target.fields.set(name, try self.value())
        self.depth := depth
        return Ok(None)

    # The parts of a key, and the spaces behind it
    fn names(self) -> Result[list[string], TextError]:
        let found = [try self.name()]
        self.skip_spaces()
        loop self.next() == b'.':
            self.at += 1
            self.skip_spaces()
            found.append(try self.name())
            self.skip_spaces()
        return Ok(found)

    fn name(self) -> Result[string, TextError]:
        if self.next() == b'"' or self.next() == b'\'':
            return self.text(1)
        let start = self.at
        self.piece.clear()
        loop is_plain(self.next()):
            self.piece.append(self.next())
            self.at += 1
        if self.at == start:
            return Err(self.expected('a key'))
        return Ok(encoding.from_utf8_lossy(self.piece))

    fn value(self) -> Result[Json, TextError]:
        let next = self.next()
        if next == b'"' or next == b'\'':
            let data = self.data
            let many = data.get(self.at + 1) == next and data.get(self.at + 2) == next
            return Ok(try self.text(many ? 3 : 1))
        if next == b'[':
            return Ok(try self.items())
        if next == b'{':
            return Ok(try self.braces())
        if is_digit(next):
            let length = self.digits_at(self.at)
            let mark = self.data.get(self.at + length)
            if (length == 4 and mark == b'-') or (length == 2 and mark == b':'):
                return Ok(try self.moment())
        let start = self.at
        let signed = next == b'-' or next == b'+'
        if signed:
            self.at += 1
        if is_digit(self.next()):
            return Ok(try self.amount(start))
        let word = self.word()
        self.at += word.len()
        if word == 'inf' or word == 'nan':
            let infinite: float64 = 1e308 * 10.0
            let number = word == 'nan' ? infinite - infinite : infinite
            return Ok(next == b'-' ? -number : number)
        if (word == 'true' or word == 'false') and not signed:
            return Ok(word == 'true')
        self.at := start
        return Err(self.expected('a value'))

    fn open(self) -> Result[None, TextError]:
        if self.depth == MAX_DEPTH:
            return Err(self.problem(self.at, `more than {MAX_DEPTH} values inside each other`))
        self.depth += 1
        self.at += 1
        return Ok(None)

    fn items(self) -> Result[list[Json], TextError]:
        try self.open()
        let found: list[Json] = []
        try self.skip_lines()
        loop self.next() != b']':
            found.append(try self.value())
            try self.skip_lines()
            if self.next() == b',':
                self.at += 1
                try self.skip_lines()
            else if self.next() != b']':
                return Err(self.expected('\',\' or \']\''))
        self.at += 1
        self.depth -= 1
        return Ok(found)

    # A table on one line
    fn braces(self) -> Result[map[string, Json], TextError]:
        try self.open()
        let table = Table(self.depth, DEFINED)
        self.skip_spaces()
        if self.next() != b'}':
            loop true:
                try self.pair(table)
                self.skip_spaces()
                if self.next() == b'}':
                    break
                if self.next() != b',':
                    return Err(self.expected('\',\' or \'}\''))
                self.at += 1
                self.skip_spaces()
        self.at += 1
        self.depth -= 1
        return Ok(table.fields)

    # A text between quotes, one or three of them on each side
    fn text(self, quotes: int64) -> Result[string, TextError]:
        let data = self.data
        let start = self.at
        let mark = data.get(start)
        let end = data.len() - 1
        let found = self.piece
        found.clear()
        let at = start + quotes
        if quotes == 3 and data.get(at) == b'\n':
            at += 1
        loop at < end:
            let next = data.get(at)
            if next == mark:
                let same: int64 = 1
                loop same < 5 and data.get(at + same) == mark:
                    same += 1
                if quotes == 1 or same >= 3:
                    # Up to two quotes before the three that end the text are a part of it.
                    for _ in quotes..(quotes == 1 ? 1 : same):
                        found.append(mark)
                    self.at := at + (quotes == 1 ? 1 : same)
                    return Ok(encoding.from_utf8_lossy(found))
                for _ in 0..same:
                    found.append(mark)
                at += same
            else if next == b'\\' and mark == b'"':
                at := try self.escape(at, found, quotes == 3)
            else if is_control(next) and (quotes == 1 or next != b'\n'):
                return Err(self.problem(at, `a text cannot have {self.described(at)}`))
            else:
                found.append(next)
                at += 1
        return Err(self.problem(start, 'a text that does not end'))

    # Adds the character of the escape at `at`. Returns the place behind it. In a text of several lines, a backslash at
    # the end of a line takes the space up to the next character away.
    fn escape(self, at: int64, found: list[byte], many: bool) -> Result[int64, TextError]:
        let data = self.data
        let kind = data.get(at + 1)
        let place = at + 1
        loop many and (data.get(place) == b' ' or data.get(place) == b'\t'):
            place += 1
        if many and data.get(place) == b'\n':
            loop data.get(place) == b' ' or data.get(place) == b'\t' or data.get(place) == b'\n':
                place += 1
            return Ok(place)
        if kind == b'u' or kind == b'U':
            let count: int64 = kind == b'u' ? 4 : 8
            let code = try self.hexadecimal(at, count)
            if code > 0x10ffff or (code >= 0xd800 and code < 0xe000):
                return Err(self.problem(at, 'an escape for no character'))
            self.add_character(int32(code), found)
            return Ok(at + 2 + count)
        let meant = match kind:
            b'n' => b'\n'
            b't' => b'\t'
            b'r' => b'\r'
            b'b' => b'\x08'
            b'f' => b'\x0c'
            b'"' => kind
            b'\\' => kind
            _ => byte(0)
        if meant == byte(0):
            return Err(self.problem(at, `a text cannot have a backslash before {self.described(at + 1)}`))
        found.append(meant)
        return Ok(at + 2)

    fn digits_at(self, at: int64) -> int64:
        let count: int64 = 0
        loop is_digit(self.data.get(at + count)):
            count += 1
        return count

    # A number from `start`, whose first digit is at `at`. The underscores between its digits do not count.
    fn amount(self, start: int64) -> Result[Json, TextError]:
        let data = self.data
        let first = self.at
        let base = match data.get(first + 1):
            b'x' => 16
            b'o' => 8
            b'b' => 2
            _ => 10
        self.piece.clear()
        if base != 10 and data.get(first) == b'0' and first == start:
            self.at += 2
            return Ok(try self.whole(start, base))
        if data.get(start) == b'-':
            self.piece.append(b'-')
        try self.digits()
        if data.get(first) == b'0' and self.at > first + 1:
            return Err(self.problem(first, 'a number cannot start with 0 and another digit'))
        let real = false
        if self.next() == b'.':
            real := true
            try self.digits()
        if self.next() == b'e' or self.next() == b'E':
            real := true
            if data.get(self.at + 1) == b'-' or data.get(self.at + 1) == b'+':
                self.piece.append(b'e')
                self.at += 1
            try self.digits()
        let number = Cursor(encoding.from_utf8_lossy(self.piece)).number()
        return match number:
            Ok(value) => Ok(value)
            Err(_) => Err(self.problem(start, `{real ? 'a float64' : 'an int64'} cannot hold this number`))

    # Adds the character at `at` when it is no digit, and the digits from there on.
    fn digits(self) -> Result[None, TextError]:
        if not is_digit(self.next()):
            self.piece.append(self.next())
            self.at += 1
        loop true:
            if not is_digit(self.next()):
                return Err(self.expected('a digit'))
            loop is_digit(self.next()):
                self.piece.append(self.next())
                self.at += 1
            if self.next() != b'_':
                return Ok(None)
            self.at += 1

    # The digits of a number in another base than 10
    fn whole(self, start: int64, base: int64) -> Result[int64, TextError]:
        let number: int64 = 0
        loop true:
            if not is_hexadecimal(self.next()):
                return Err(self.expected('a digit'))
            loop is_hexadecimal(self.next()):
                let next = self.next()
                let digit = int64(is_digit(next) ? next - b'0' : (next | 0x20) - b'a' + 10)
                if digit >= base:
                    return Err(self.problem(self.at, `a number in base {base} cannot have this digit`))
                if number > (9223372036854775807 - digit) // base:
                    return Err(self.problem(start, 'an int64 cannot hold this number'))
                number := number * base + digit
                self.at += 1
            if self.next() != b'_':
                return Ok(number)
            self.at += 1

    # A date, a time, or both. The text of the document is the value.
    fn moment(self) -> Result[string, TextError]:
        let data = self.data
        let start = self.at
        let dated = data.get(start + 4) == b'-'
        if dated:
            let year = try self.part(4, 0, 9999, 'a year')
            try self.mark(b'-')
            let month = try self.part(2, 1, 12, 'a month')
            try self.mark(b'-')
            try self.part(2, 1, days_of(year, month), 'a day of this month')
        let next = self.next()
        let timed = next == b'T' or next == b't' or (next == b' ' and is_digit(data.get(self.at + 1)))
        if timed or not dated:
            if dated:
                self.at += 1
            try self.clock()
            if dated:
                try self.offset()
        let shown: list[byte] = []
        for place in start..self.at:
            shown.append(data.get(place))
        return Ok(encoding.from_utf8_lossy(shown))

    fn clock(self) -> Result[None, TextError]:
        try self.part(2, 0, 23, 'an hour')
        try self.mark(b':')
        try self.part(2, 0, 59, 'a minute')
        try self.mark(b':')
        # The last minute of some years has a second more.
        try self.part(2, 0, 60, 'a second')
        if self.next() == b'.':
            self.at += 1
            if not is_digit(self.next()):
                return Err(self.expected('a digit'))
            self.at += self.digits_at(self.at)
        return Ok(None)

    fn offset(self) -> Result[None, TextError]:
        let next = self.next()
        if next == b'Z' or next == b'z':
            self.at += 1
        else if next == b'+' or next == b'-':
            self.at += 1
            try self.part(2, 0, 23, 'an hour')
            try self.mark(b':')
            try self.part(2, 0, 59, 'a minute')
        return Ok(None)

    # A number with a fixed count of digits
    fn part(self, count: int64, low: int32, high: int32, what: string) -> Result[int32, TextError]:
        let start = self.at
        let number = 0
        for _ in 0..count:
            if not is_digit(self.next()):
                return Err(self.expected('a digit'))
            number := number * 10 + (self.next() - b'0')
            self.at += 1
        if number < low or number > high:
            return Err(self.problem(start, `{number} is not {what}`))
        return Ok(number)

    fn mark(self, wanted: byte) -> Result[None, TextError]:
        if self.next() != wanted:
            return Err(self.expected(wanted == b':' ? '\':\'' : '\'-\''))
        self.at += 1
        return Ok(None)

    pub override fn described(self, at: int64) -> string:
        return self.data.get(at) == b'\n' ? 'the end of the line' : super.described(at)

fn is_control(value: byte) -> bool:
    return (value < b' ' and value != b'\t') or value == b'\x7f'

# Whether a key can have a character without quotes
fn is_plain(value: byte) -> bool:
    return is_letter(value) or is_digit(value) or value == b'_' or value == b'-'

fn days_of(year: int32, month: int32) -> int32:
    if month == 2:
        return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) ? 29 : 28
    return month == 4 or month == 6 or month == 9 or month == 11 ? 30 : 31

export fn dump[T: ToJson](value: T) -> Result[string, TomlError]:
    return match value.to_json():
        fields: map[string, Json] => written(fields)
        _ => Err(TomlError { message: 'a TOML document is a table, so only a map or a record can become one' })

fn written(fields: map[string, Json]) -> Result[string, TomlError]:
    let writer = Writer()
    try writer.table(fields, '', '', 1)
    return Ok(''.join(writer.parts))

class Writer:
    pub parts: list[string] = []

    # `name` is that of the header and `path` that of an error.
    pub fn table(self, fields: map[string, Json], name: string, path: string, level: int32) -> Result[None, TomlError]:
        try check(level)
        for field, value in fields:
            if value is not None and not is_section(value):
                self.parts.append(key(field))
                self.parts.append(' = ')
                # Only a list can fail here, so only a list needs its place.
                try self.value(value, value is list[Json] ? below(path, field) : '', level)
                self.parts.append('\n')
        for field, value in fields:
            if value is map[string, Json]:
                let inner = dotted(name, field)
                if not only_tables(value):
                    self.header('[', inner, ']\n')
                try self.table(value, inner, below(path, field), level + 1)
            else if value is list[Json] and only_maps(value):
                try self.tables(value, dotted(name, field), below(path, field), level + 1)
        return Ok(None)

    fn tables(self, items: list[Json], name: string, path: string, level: int32) -> Result[None, TomlError]:
        try check(level)
        for index in 0..items.len():
            self.header('[[', name, ']]\n')
            let item = items.get(index)
            if item is map[string, Json]:
                try self.table(item, name, `{path}[{index}]`, level + 1)
        return Ok(None)

    fn header(self, open: string, name: string, close: string) -> None:
        if self.parts.len() > 0:
            self.parts.append('\n')
        self.parts.append(open)
        self.parts.append(name)
        self.parts.append(close)

    fn value(self, value: Json, path: string, level: int32) -> Result[None, TomlError]:
        match value:
            None => try missing(path)
            flag: bool => self.parts.append(flag ? 'true' : 'false')
            number: int64 => self.parts.append(string(number))
            number: float64 => self.parts.append(real_text(number))
            text: string => self.text(text)
            items: list[Json] => try self.items(items, path, level + 1)
            fields: map[string, Json] => try self.braces(fields, path, level + 1)
        return Ok(None)

    # A text with nothing to escape goes in as it is.
    fn text(self, value: string) -> None:
        if not is_verbatim(value):
            self.parts.append(quoted_text(value))
            return
        self.parts.append('"')
        self.parts.append(value)
        self.parts.append('"')

    fn items(self, items: list[Json], path: string, level: int32) -> Result[None, TomlError]:
        try check(level)
        self.parts.append('[')
        for index in 0..items.len():
            self.parts.append(index > 0 ? ', ' : '')
            try self.value(items.get(index), `{path}[{index}]`, level)
        self.parts.append(']')
        return Ok(None)

    fn braces(self, fields: map[string, Json], path: string, level: int32) -> Result[None, TomlError]:
        try check(level)
        self.parts.append('{')
        let first = true
        for field, value in fields:
            if value is not None:
                self.parts.append(first ? ' ' : ', ')
                self.parts.append(key(field))
                self.parts.append(' = ')
                try self.value(value, below(path, field), level)
                first := false
        self.parts.append(first ? '}' : ' }')
        return Ok(None)

fn problem(path: string, what: string) -> TomlError:
    return TomlError { message: path == '' ? what : `{path}: {what}`, path: path }

# A field that is None is left out, but in a list the others would change their places.
fn missing(path: string) -> Result[None, TomlError]:
    return Err(problem(path, 'a list in TOML cannot have a None'))

fn check(level: int32) -> Result[None, TomlError]:
    return level > MAX_DEPTH ? Err(problem('', `more than {MAX_DEPTH} values inside each other`)) : Ok(None)

fn below(path: string, name: string) -> string:
    return path == '' ? name : `{path}.{name}`

# The name of a header inside the one of `name`
fn dotted(name: string, field: string) -> string:
    return name == '' ? key(field) : `{name}.{key(field)}`

# Whether a header starts the value, and not its key
fn is_section(value: Json) -> bool:
    return value is map[string, Json] or (value is list[Json] and only_maps(value))

fn only_maps(items: list[Json]) -> bool:
    for item in items:
        if item is not map[string, Json]:
            return false
    return items.len() > 0

# Whether a table needs no header, because those of the tables inside make it
fn only_tables(fields: map[string, Json]) -> bool:
    let tables = 0
    for _, value in fields:
        if is_section(value):
            tables += 1
        else if value is not None:
            return false
    return tables > 0

fn key(name: string) -> string:
    for symbol in name:
        let code = int32(symbol)
        if code >= 0x80 or not is_plain(byte(code)):
            return quoted_text(name)
    return name == '' ? '""' : name

# Whether a text needs only the quotes around it
fn is_verbatim(text: string) -> bool:
    for symbol in text:
        if symbol < c' ' or symbol == c'"' or symbol == c'\\' or symbol == c'\u{7f}':
            return false
    return true

fn quoted_text(text: string) -> string:
    return quoted(text).replace('\u{7f}', '\\u007F')

fn real_text(value: float64) -> string:
    if value != value:
        return 'nan'
    return match float_text(value):
        Ok(text) => text
        Err(_) => value > 0.0 ? 'inf' : '-inf'
