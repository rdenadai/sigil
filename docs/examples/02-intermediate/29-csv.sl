# Read and write CSV: whole texts as maps and lists, and files row by row.

import std.formats.csv as csv
import std.files.io as io
from std.formats.csv import CsvError
from std.formats.json import Json

fn oldest(text: string) -> Result[string, CsvError]:
    let name = 'nobody'
    let most = -1
    for person in try csv.parse(text):
        # Every field is a text.
        let age = int32(person.get('age', '0'))
        if age > most:
            most := age
            name := person.get('name', '')
    return Ok(name)

fn show(text: string) -> None:
    match oldest(text):
        Ok(name) => print(name)
        Err(error) => print(error.message)

fn adult(person: map[string, string]) -> bool:
    return int32(person.get('age', '0')) >= 18

# Any source of lines will do: an open file, `io.stdin()`, or this buffer.
fn count(text: string) -> Result[int32, Error]:
    let rows = 0
    for _ in csv.read(io.buffer(text).lines()):
        rows += 1
    return Ok(rows)

fn main() -> Result[None, Error]:
    show('name,age\nAna,41\n"Souza, Bia",67\n')
    show('')
    show('name,age\nAna\n')
    show('name,age\n"Ana,41\n')

    for row in try csv.parse_rows('a;"b;c"\n"two\nlines"', delimiter=';'):
        print(row)

    let people: list[map[string, Json]] = [
        {'name': 'Ana "Lu"', 'age': 41, 'tall': true},
        {'name': 'Bia, the 2nd', 'age': None},
    ]
    print(try csv.dump(people))
    print(try csv.dump_rows([[1, 2.5], ['', None]]))

    # From one file to another, with one row in memory
    let source = io.buffer('name,age\nAna,41\nCaio,7\nBia,18\n')
    let adults = io.buffer()
    try csv.write(adults, csv.read(source.lines()) |> filter(adult))
    print(try adults.text())

    match count('a,b\n1,2\n3\n'):
        Ok(rows) => print(rows)
        Err(error) => print(error.message)
    return Ok(None)
