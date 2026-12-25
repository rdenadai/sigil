# Facts about std.formats.csv that hold for every text. `tests/e2e/properties` runs this file.

import std.formats.csv as csv
import std.files.io as io
from std.formats.csv import CsvError
from std.formats.json import Json
from std.language.testing import Draw

fn field() -> string & {Draw}:
    let parts = ['a', ',', ';', '"', '\n', '\r', '\r\n', ' ', 'é', '\u{feff}', '\u{0}', '=']
    let text = ''
    for _ in 0..perform Draw.choice(4):
        text := `{text}{parts.get(perform Draw.choice(12))}`
    return text

fn a_row(fields: int32) -> list[string] & {Draw}:
    let found: list[string] = []
    for _ in 0..fields:
        found.append(field())
    return found

fn some_rows() -> list[list[string]] & {Draw}:
    let found: list[list[string]] = []
    for _ in 0..perform Draw.choice(5):
        found.append(a_row(perform Draw.int32(1, 4)))
    return found

fn delimiter() -> string & {Draw}:
    return [',', ';', '\t', 'é'].get(perform Draw.choice(4))

pure fn as_json(rows: list[list[string]]) -> list[list[Json]]:
    let found: list[list[Json]] = []
    for row in rows:
        let fields: list[Json] = []
        for text in row:
            fields.append(text)
        found.append(fields)
    return found

test 'rows that were written read back equal'(rows: list[list[string]] from some_rows(), separator: string from delimiter()):
    let text = csv.dump_rows(as_json(rows), separator) |> text_of()
    assert_eq(csv.parse_rows(text, separator) |> rows_of(), rows)
    # A writer gets the same text, row by row.
    let out = io.buffer()
    assert_eq(csv.write_rows(out, iter(as_json(rows)), separator), Ok(None))
    assert_eq(out.text(), Ok(text))

fn some_maps() -> list[map[string, Json]] & {Draw}:
    let found: list[map[string, Json]] = []
    for _ in 0..perform Draw.choice(4):
        found.append({'a': field(), 'b,"': field(), '': field()})
    return found

pure fn as_json_maps(rows: list[map[string, string]]) -> Result[list[map[string, Json]], PipelineError]:
    let found: list[map[string, Json]] = []
    for row in rows:
        let fields: map[string, Json] = {}
        for entry in iter(row):
            fields.set(entry.key, entry.value)
        found.append(fields)
    return Ok(found)

test 'maps that were written read back equal'(maps: list[map[string, Json]] from some_maps()):
    let read = csv.parse(csv.dump(maps) |> text_of()) |> maps_of()
    assert_eq(as_json_maps(read), Ok(maps))

fn any_text() -> string & {Draw}:
    let parts = ['a', 'é', ',', '"', '""', '\n', '\r\n', ' ', '\u{feff}']
    let text = ''
    for _ in 0..perform Draw.size():
        text := `{text}{parts.get(perform Draw.choice(9))}`
    return text

fn one_by_one(text: string) -> Result[list[list[string]], Error]:
    return Ok(try csv.read_rows(io.buffer(text).lines()) |> to_list())

test 'both forms give the same rows and the same errors'(text: string from any_text()):
    let whole = csv.parse_rows(text)
    match one_by_one(text):
        # `lines()` takes the end of a line away, also inside a field.
        Ok(rows) => assert_eq(rows, with_new_lines(rows_of(whole)))
        Err(error) => assert_eq(error.message, whole |> error_of())

fn with_new_lines(rows: list[list[string]]) -> list[list[string]]:
    let found: list[list[string]] = []
    for row in rows:
        let fields: list[string] = []
        for text in row:
            fields.append(text.replace('\r\n', '\n'))
        found.append(fields)
    return found

fn text_of(found: Result[string, CsvError]) -> string:
    return match found:
        Ok(text) => text
        Err(error) => error.message

fn error_of(found: Result[list[list[string]], CsvError]) -> string:
    return match found:
        Ok(_) => 'no error'
        Err(error) => error.message

fn rows_of(found: Result[list[list[string]], CsvError]) -> list[list[string]]:
    return match found:
        Ok(rows) => rows
        Err(error) => [[error.message]]

fn maps_of(found: Result[list[map[string, string]], CsvError]) -> list[map[string, string]]:
    return match found:
        Ok(rows) => rows
        Err(error) => [{'error': error.message}]
