# `std.formats.csv`: CSV

**Status: implemented.**

CSV is the text format of tables: spreadsheets, banks, and databases write it. A row is a `map`
when the first row of the text has the names of the fields:

```sigil
import std.formats.csv as csv

fn main() -> Result[None, Error]:
    let people = try csv.parse('name,age\nAna,41\n"Souza, Bia",7\n')
    for person in people:
        let age = int32(person.get('age', ''))
        print(`{person.get('name', '')} is {age}`)

    print(try csv.dump([
        {'name': 'Ana', 'age': 41},
        {'name': 'Souza, Bia', 'age': None},
    ]))
    return Ok(None)
```

This prints `Ana is 41`, `Souza, Bia is 7`, and a text with the rows `name,age`, `Ana,41`, and
`"Souza, Bia",`. Complete program: [`29-csv.sl`](../../../examples/02-intermediate/29-csv.sl).

## Whole texts

```text
fn parse(text: string, delimiter: string = ',') -> Result[list[map[string, string]], CsvError]
fn parse_rows(text: string, delimiter: string = ',') -> Result[list[list[string]], CsvError]
fn dump(rows: list[map[string, Json]], delimiter: string = ',') -> Result[string, CsvError]
fn dump_rows(rows: list[list[Json]], delimiter: string = ',') -> Result[string, CsvError]
```

- `parse_rows` and `dump_rows` are for a text without names. Each row is a list.
- Every field that is read is a text, because CSV does not say what a field is: `01310` can be a
  postal code. `int32(text)` converts it and stops the program on a wrong text, and
  `int32.parse(text)` gives a `Result`.
- The values that `dump` takes are texts, numbers, booleans, and `None`, which is an empty field.
  They have the type [`Json`](json.md#the-type-json). A list or a map in a field is an error.
- `dump` takes the names from the first row. In another row, a missing key is an empty field, and
  a key that the first row does not have is an error.
- `delimiter` is one character, such as `';'` or `'\t'`.
- All four are [pure](../../04-expert/12-pure-functions.md).

## Large files, row by row

`read` and `write` do the same with one row in memory at a time, so a file can be larger than the
memory:

```sigil
import std.formats.csv as csv
import std.files.fs as fs

fn adult(person: map[string, string]) -> bool:
    return int32(person.get('age', '0')) >= 18

fn main() -> Result[None, Error]:
    let source = try fs.open('people.csv')
    let adults = try fs.create('adults.csv')
    try csv.write(adults, csv.read(source.lines()) |> filter(adult))
    return Ok(None)
```

```text
fn read(lines: Iterator[string], delimiter: string = ',') -> Iterator[map[string, string]]
fn read_rows(lines: Iterator[string], delimiter: string = ',') -> Iterator[list[string]]
fn write(out: Writer, rows: Iterator[map[string, Json]], delimiter: string = ',') -> Result[None, Error]
fn write_rows(out: Writer, rows: Iterator[list[Json]], delimiter: string = ',') -> Result[None, Error]
```

- `read` takes the lines of an open [file](../files/io.md), of `io.stdin()`, or of a buffer. Its result is an
  [iterator](../../04-expert/07-iterators.md) for a `for` loop or a pipeline. It reads no more lines
  than the program asks for.
- `lines()` drops the end of each line, so a `\r\n` inside a field in quotes becomes `\n`.
- `write` does not close the file.
- A wrong row ends the iterator with a `PipelineError`, whose `code` is `csv` and whose `message` is
  the one of `parse`. The program has used the rows before it by then. When it must have all rows or
  none, use `parse`, or read the file once to check it.

## The format

The rules are those of RFC 4180, with the small differences of real files:

- A line ends with `\n` or `\r\n`, and `dump` writes `\n`. Empty lines are skipped.
- A field in quotes can contain the delimiter, new lines, and `""` for one quote. `dump` writes
  quotes only when a field needs them.
- Spaces belong to the field.
- A byte order mark at the start of the text is skipped.

`CsvError` is a record:

| Field | Value |
|---|---|
| `message: string` | the place and the problem, as in `line 3, column 1: expected 2 fields but got 3` |
| `line: int64`, `column: int64` | the place, from 1. The column counts characters. Both are 0 in an error of `dump` or of the delimiter |

These are errors: a quote that is never closed, a text after the closing quote, a quote inside a
field that does not start with one, and for `parse` and `read` a row with more or fewer fields
than there are names, or the same name twice.

## Formulas

**A spreadsheet runs a field that starts with `=`, `+`, `-`, or `@` as a formula.** `dump` and
`write` do not change such a field: a negative number starts with `-` too, and other programs read
the same file. When your program writes the text of strangers to a file that somebody opens in a
spreadsheet, check those fields first. A common way is to put a `'` before the text.

[Standard library](../README.md)

Designed in: [SEP-066: CSV](../../../proposals/066-csv.md).
