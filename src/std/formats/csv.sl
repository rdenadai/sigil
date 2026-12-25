module std.formats.csv

import std.formats.encoding as encoding
from std.files.io import IoError, Writer
from std.formats.json import Json

# Both start at 1, and the column counts characters. An error that is not in a text, such as one of `dump`, has 0 in
# both.
export record CsvError:
    message: string
    line: int64
    column: int64

# The rows of a text whose first row has the names of the fields.
export pure fn parse(text: string, delimiter: string = ',') -> Result[list[map[string, string]], CsvError]:
    let scanner = try scanner_of(delimiter)
    scanner.feed(text)
    let found: list[map[string, string]] = []
    loop true:
        let row = try scanner.named_row()
        if row is map[string, string]:
            found.append(row)
        else:
            break
    try scanner.finish()
    return Ok(found)

# The rows of a text without names.
export pure fn parse_rows(text: string, delimiter: string = ',') -> Result[list[list[string]], CsvError]:
    let scanner = try scanner_of(delimiter)
    scanner.feed(text)
    let found: list[list[string]] = []
    loop true:
        let row = try scanner.row()
        if row is list[string]:
            found.append(row)
        else:
            break
    try scanner.finish()
    return Ok(found)

# As `parse`, but one row at a time. `lines` have no end of line, as those of `File.lines()`.
export fn read(lines: Iterator[string], delimiter: string = ',') -> Iterator[map[string, string]]:
    let scanner = try carried(scanner_of(delimiter))
    for line in lines:
        scanner.feed(line)
        loop true:
            let row = try carried(scanner.named_row())
            if row is map[string, string]:
                yield row
            else:
                break
    try carried(scanner.finish())

# As `parse_rows`, but one row at a time.
export fn read_rows(lines: Iterator[string], delimiter: string = ',') -> Iterator[list[string]]:
    let scanner = try carried(scanner_of(delimiter))
    for line in lines:
        scanner.feed(line)
        loop true:
            let row = try carried(scanner.row())
            if row is list[string]:
                yield row
            else:
                break
    try carried(scanner.finish())

fn carried[T](result: Result[T, CsvError]) -> Result[T, PipelineError]:
    return match result:
        Ok(value) => Ok(value)
        Err(error) => Err(PipelineError { code: 'csv', message: error.message })

fn scanner_of(delimiter: string) -> Result[Scanner, CsvError]:
    return Ok(Scanner(encoding.utf8(try checked(delimiter))))

fn checked(delimiter: string) -> Result[string, CsvError]:
    if delimiter.len() != 1 or delimiter == '"' or delimiter == '\n' or delimiter == '\r':
        return Err(no_place('the delimiter has to be one character, and no double quote or new line'))
    return Ok(delimiter)

# An error that comes from a value and not from a text
fn no_place(message: string) -> CsvError:
    return CsvError { message: message, line: 0, column: 0 }

# Takes a text in pieces, each with whole lines, and gives its rows. A field in quotes can go on in the next piece.
class Scanner:
    separator: list[byte]
    # The bytes of the piece and a new line, so that every row in it has an end.
    data: list[byte] = []
    at: int64 = 0
    # The line of `at`, and where it starts in `data`
    line: int64 = 1
    line_start: int64 = 0
    # The row that is being read, and the line where it starts
    fields: list[string] = []
    row_line: int64 = 1
    # The parts of a field in quotes: a double quote inside it ends one, and so does the end of the piece.
    parts: list[string] = []
    # The place of the quote that is still open. Its line is 0 without one.
    quote_line: int64 = 0
    quote_column: int64 = 0
    names: list[string] = []

    fn new(separator: list[byte]):
        self.separator = separator

    fn feed(self, text: string) -> None:
        # A byte order mark is no part of the first field.
        let skipped: int64 = self.line == 1 and text.starts_with('\u{feff}') ? 3 : 0
        let data = encoding.utf8(text)
        data.append(b'\n')
        self.data := data
        self.at := skipped
        self.line_start := skipped

    fn finish(self) -> Result[None, CsvError]:
        if self.quote_line > 0:
            return Err(problem(self.quote_line, self.quote_column, 'this quote is never closed'))
        return Ok(None)

    # The next row, or None at the end of the piece
    fn row(self) -> Result[Option[list[string]], CsvError]:
        let data = self.data
        let fields = self.fields
        let comma = self.separator.get(0)
        let width = self.separator.len()
        let end = data.len()
        let at = self.at
        loop at < end:
            let next = data.get(at)
            let start = at
            let start_of_line = self.line_start
            if self.quote_line == 0:
                if fields.len() == 0:
                    if next == b'\n' or (next == b'\r' and data.get(at + 1) == b'\n'):
                        at += int64(next == b'\n' ? 1 : 2)
                        self.start_line(at)
                        continue
                    self.row_line := self.line
                if next == b'"':
                    self.quote_line := self.line
                    self.quote_column := 0
                    at += 1
                else:
                    loop next != b'\n' and next != b'"' and (next != comma or (width > 1 and not self.separates(at))):
                        at += 1
                        next := data.get(at)
                    if next == b'"':
                        return Err(self.problem_at(at, 'a quote inside a field that does not start with one'))
                    let last = next == b'\n' and at > start and data.get(at - 1) == b'\r' ? at - 1 : at
                    fields.append(text_between(data, start, last))
            if self.quote_line > 0:
                at := self.quoted(at)
                if self.quote_line > 0:
                    if self.quote_column == 0:
                        self.quote_column := self.column(start_of_line, start)
                    break
                next := data.get(at)
                if next == b'\r' and data.get(at + 1) == b'\n':
                    at += 1
                    next := b'\n'
                if next != b'\n' and not self.separates(at):
                    return Err(self.problem_at(at, 'text after the closing quote'))
                let parts = self.parts
                fields.append(parts.len() == 1 ? parts.get(0) : ''.join(parts))
                parts.clear()
            if next == b'\n':
                at += 1
                self.start_line(at)
                self.at := at
                self.fields := []
                return Ok(fields)
            at += width
        self.at := at
        return Ok(None)

    # Takes the text from `at` to the closing quote, and returns the place behind it. Without one, the quote stays open.
    fn quoted(self, at: int64) -> int64:
        let data = self.data
        let end = data.len()
        let start = at
        let place = at
        loop place < end:
            let next = data.get(place)
            place += 1
            if next == b'\n':
                self.start_line(place)
            else if next == b'"':
                if data.get(place) != b'"':
                    self.quote_line := 0
                    self.parts.append(text_between(data, start, place - 1))
                    return place
                # Two quotes mean one.
                self.parts.append(text_between(data, start, place))
                place += 1
                start := place
        self.parts.append(text_between(data, start, place))
        return place

    fn separates(self, at: int64) -> bool:
        let data = self.data
        let place = at
        for part in self.separator:
            if data.get(place) != part:
                return false
            place += 1
        return true

    # The next row with the names of the first one
    fn named_row(self) -> Result[Option[map[string, string]], CsvError]:
        if self.names.len() == 0:
            self.names := (try self.row()) ?? []
            let known: set[string] = {}
            for name in self.names:
                if name in known:
                    return Err(problem(self.row_line, 1, `the name '{name}' is there twice`))
                known.add(name)
        let names = self.names
        let row = try self.row()
        if row is list[string]:
            if row.len() != names.len():
                return Err(problem(self.row_line, 1, `expected {counted(names.len())} but got {row.len()}`))
            let found: map[string, string] = {}
            for index in 0..names.len():
                found.set(names.get(index), row.get(index))
            return Ok(found)
        return Ok(None)

    fn start_line(self, at: int64) -> None:
        self.line += 1
        self.line_start := at

    # The column of `at` in the line that begins at `start`
    fn column(self, start: int64, at: int64) -> int64:
        let data = self.data
        let column: int64 = 1
        for place in start..at:
            let next = data.get(place)
            # The other bytes continue a character.
            if next < b'\x80' or next >= b'\xc0':
                column += 1
        return column

    fn problem_at(self, at: int64, what: string) -> CsvError:
        return problem(self.line, self.column(self.line_start, at), what)

fn problem(line: int64, column: int64, what: string) -> CsvError:
    return CsvError { message: `line {line}, column {column}: {what}`, line: line, column: column }

fn counted(fields: int64) -> string:
    return fields == 1 ? '1 field' : `{fields} fields`

# A text with a first row of names, which are the keys of the first map. A value is written as `print` shows it.
export pure fn dump(rows: list[map[string, Json]], delimiter: string = ',') -> Result[string, CsvError]:
    let writer = RowWriter(try checked(delimiter))
    let parts: list[string] = []
    for row in rows:
        parts.append(try writer.named(row))
    return Ok(''.join(parts))

# A text without a row of names
export pure fn dump_rows(rows: list[list[Json]], delimiter: string = ',') -> Result[string, CsvError]:
    let writer = RowWriter(try checked(delimiter))
    let parts: list[string] = []
    for row in rows:
        parts.append(try writer.line(row))
    return Ok(''.join(parts))

# As `dump`, but writes each row when it gets it. Does not close `out`.
export fn write(out: Writer, rows: Iterator[map[string, Json]], delimiter: string = ',') -> Result[None, Error]:
    let writer = RowWriter(try checked(delimiter))
    for row in rows:
        try out.write(try writer.named(row))
    return Ok(None)

# As `dump_rows`, but writes each row when it gets it.
export fn write_rows(out: Writer, rows: Iterator[list[Json]], delimiter: string = ',') -> Result[None, Error]:
    let writer = RowWriter(try checked(delimiter))
    for row in rows:
        try out.write(try writer.line(row))
    return Ok(None)

class RowWriter:
    delimiter: string
    # The number of the row that is being written
    row: int64 = 0
    names: list[string] = []

    fn new(delimiter: string):
        self.delimiter = delimiter

    # The line of a row, after a line with the names if it is the first one
    fn named(self, row: map[string, Json]) -> Result[string, CsvError]:
        let first = self.row == 0
        if first:
            self.names := row.keys()
        let names = self.names
        let values: list[Json] = []
        let missing: int64 = 0
        for name in names:
            values.append(row.get(name, None))
            if name not in row:
                missing += 1
        if row.len() + missing > names.len():
            for name in row:
                if not names.contains(name):
                    return Err(no_place(`row {self.row + 1} has the key '{name}', which the first row does not have`))
        let line = try self.line(values)
        if not first:
            return Ok(line)
        let quoted: list[string] = []
        for name in names:
            quoted.append(self.quoted(name))
        return Ok(`{self.joined(quoted)}{line}`)

    fn line(self, values: list[Json]) -> Result[string, CsvError]:
        self.row += 1
        let fields: list[string] = []
        for value in values:
            fields.append(try self.text(value))
        return Ok(self.joined(fields))

    fn joined(self, fields: list[string]) -> string:
        # A line without anything is no row.
        let text = fields.len() == 1 and fields.get(0) == '' ? '""' : self.delimiter.join(fields)
        return `{text}\n`

    fn text(self, value: Json) -> Result[string, CsvError]:
        return match value:
            None => Ok('')
            flag: bool => Ok(string(flag))
            number: int64 => Ok(string(number))
            number: float64 => Ok(string(number))
            text: string => Ok(self.quoted(text))
            _: list[Json] => Err(self.no_field('list'))
            _: map[string, Json] => Err(self.no_field('map'))

    fn no_field(self, kind: string) -> CsvError:
        return no_place(`row {self.row} has a {kind}, which cannot be a field`)

    fn quoted(self, text: string) -> string:
        let plain = not (
            text.contains(self.delimiter) or text.contains('"') or text.contains('\n') or text.contains('\r')
            or text.starts_with('\u{feff}')
        )
        return plain ? text : `"{text.replace('"', '""')}"`
