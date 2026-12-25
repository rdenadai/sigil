"""What `csv.dump`, `dump_rows`, `write`, and `write_rows` give, and the life of the files and iterators.

Coverage program: docs/examples/02-intermediate/29-csv.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = """import std.formats.csv as csv
import std.files.fs as fs
import std.files.io as io
import std.chrono.time as time
from std.formats.csv import CsvError
from std.formats.json import Json

fn show(found: Result[string, CsvError]) -> None:
    match found:
        Ok(text) => print(text)
        Err(error) => print(`{error.line} {error.column} {error.message}`)

"""


def test_maps(tmp_path: Path) -> None:
    source = f"""{HEADER}fn main() -> Result[None, Error]:
    let rows: list[map[string, Json]] = [
        {{'name': 'Ana', 'a,b': 41}},
        {{'a,b': None, 'name': ' x '}},
        {{}},
        {{'a,b': true}},
        {{'name': 1.5, 'a,b': '=1+1'}},
    ]
    show(csv.dump(rows))
    show(csv.dump(rows, delimiter='\\t'))
    show(csv.dump([]))
    show(csv.dump([{{'': None}}]))
    show(csv.dump([{{'a': 1}}, {{'a': 1, 'b': None}}]))
    show(csv.dump([{{'a': 1}}, {{'b': 2}}]))
    show(csv.dump([{{'a': 1}}, {{'a': [1]}}]))
    show(csv.dump([{{'a': {{'b': 1}}}}]))
    show(csv.dump(rows, delimiter='"'))
    show(csv.dump([], delimiter=',,'))
    # What `parse` gives can be written again.
    let text = 'a,b\\n1,"x\\ny"\\n'
    print((try csv.dump(try csv.parse(text))) == text)
    return Ok(None)
"""
    delimiter = "0 0 the delimiter has to be one character, and no double quote or new line\n"
    expected = (
        'name,"a,b"\nAna,41\n x ,\n,\n,true\n1.5,=1+1\n\n'
        "name\ta,b\nAna\t41\n x \t\n\t\n\ttrue\n1.5\t=1+1\n\n"
        '\n""\n""\n\n'
        "0 0 row 2 has the key 'b', which the first row does not have\n"
        "0 0 row 2 has the key 'b', which the first row does not have\n"
        "0 0 row 2 has a list, which cannot be a field\n"
        "0 0 row 1 has a map, which cannot be a field\n" + delimiter * 2 + "true\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_rows(tmp_path: Path) -> None:
    source = f"""{HEADER}fn main() -> None:
    show(csv.dump_rows([
        ['a', 'b;c', 'say "hi"', 'x\\ny', 'x\\ry', '\\u{{feff}}z', 'z\\u{{feff}}', '', None, false, -7, 2.0],
        [''],
        [None],
        ['', ''],
        [],
        ['last'],
    ], delimiter=';'))
    show(csv.dump_rows([]))
    show(csv.dump_rows([[1], [2, {{'a': 1}}]]))
"""
    expected = (
        'a;"b;c";"say ""hi""";"x\ny";"x\ry";"\ufeffz";z\ufeff;;;false;-7;2\n""\n""\n;\n\nlast\n\n\n'
        "0 0 row 2 has a map, which cannot be a field\n"
    )
    program = run_program(tmp_path, source, capture_native_output=True)
    assert program.returncode == 0, program.stderr
    # The text mode of subprocess would change the `\r`.
    assert program.stdout.replace("\r", "\n") == expected.replace("\r", "\n")


def test_from_one_file_to_another(tmp_path: Path) -> None:
    data = tmp_path / "people.csv"
    data.write_text('name,age\nAna,41\n"Bia, the 2nd",7\nCaio,19\n')
    source = f"""{HEADER}fn adult(person: map[string, string]) -> bool:
    return int32(person.get('age', '0')) >= 18

fn main() -> Result[None, Error]:
    let source = try fs.open('{data}')
    let adults = try fs.create('{tmp_path}/adults.csv')
    try csv.write(adults, csv.read(source.lines()) |> filter(adult))
    try adults.close()
    print(try fs.read_text('{tmp_path}/adults.csv'))

    let out = io.buffer()
    let rows: list[list[Json]] = [[1, 'a'], [2, 'b,c']]
    try csv.write_rows(out, iter(rows))
    # `write` does not close what it writes to.
    try out.write('end')
    print(try out.text())

    let wrong: list[list[Json]] = [[1], [[2]], [3]]
    let partly = io.buffer()
    match csv.write_rows(partly, iter(wrong)):
        Ok(_) => print('no error')
        Err(error) => print(error.message)
    print(try partly.text())
    match csv.write_rows(partly, iter(wrong), delimiter=''):
        Ok(_) => print('no error')
        Err(error) => print(error is CsvError)
    # An error of what is read ends the writing.
    match csv.write(partly, csv.read(io.buffer('a\\n1,2').lines())):
        Ok(_) => print('no error')
        Err(error) => print(error.message)
    try adults.write('x')
    return Ok(None)
"""
    expected = (
        'name,age\nAna,41\nCaio,19\n\n1,a\n2,"b,c"\nend\nrow 2 has a list, which cannot be a field\n1\n\ntrue\n'
        "line 2, column 1: expected 1 field but got 2\n"
    )
    run_with_asan(tmp_path, source, expected, exit_code=1)


def test_an_iterator_that_is_dropped_early(tmp_path: Path) -> None:
    source = f"""{HEADER}fn numbers() -> Iterator[string]:
    try:
        yield 'n,m'
        for n in 0..1000000:
            yield `{{n}},"a`
            yield 'b"'
    finally:
        print('source ends')

fn main() -> Result[None, Error]:
    for row in csv.read(numbers()):
        print(row)
        if row.get('n', '') == '1':
            break
    print(csv.read_rows(numbers()) |> take(2) |> to_list())
    # In the middle of a field
    let kept = csv.read_rows(numbers())
    print(try next(kept))
    csv.read(numbers())
    return Ok(None)
"""
    expected = (
        "{n: 0, m: a\nb}\n{n: 1, m: a\nb}\nsource ends\nsource ends\nOk([[n, m], [0, a\nb]])\n[n, m]\nsource ends\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_file_that_is_closed_while_it_is_read(tmp_path: Path) -> None:
    data = tmp_path / "rows.csv"
    data.write_text("a,b\n" * 3)
    source = f"""{HEADER}fn main() -> Result[None, Error]:
    let file = try fs.open('{data}')
    let rows = csv.read_rows(file.lines())
    print(try next(rows))
    try file.close()
    for _ in 0..2:
        match next(rows):
            Ok(row) => print(row)
            Err(error) => print(error.code)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "[a, b]\nclosed\nclosed\n")


def test_other_kinds_of_functions(tmp_path: Path) -> None:
    require_libuv()
    source = f"""{HEADER}import std.concurrent.worker as worker

effect Seen:
    fn row(fields: int64) -> int64:
        ...

pure fn sizes() -> list[int64]:
    return match csv.parse_rows('a,b\\nc'):
        Ok(rows) => [rows.len(), rows.get(0).len()]
        Err(_) => []

fn each_row(text: string) -> Result[int64, Error] & {{Seen}}:
    let sum: int64 = 0
    for row in csv.read_rows(io.buffer(text).lines()):
        sum += perform Seen.row(row.len())
    return Ok(sum)

async fn total(text: string) -> Result[int64, Error]:
    let sum: int64 = 0
    for row in csv.read(io.buffer(text).lines()):
        await time.sleep(time.milliseconds(1))
        sum += row.len()
    return Ok(sum)

fn in_worker(text: string) -> Result[list[map[string, string]], CsvError]:
    return csv.parse(text)

async fn main() -> Result[None, Error]:
    print(comptime sizes())
    let done: Result[int64, Error] = handle each_row('a\\nb,c'):
        effect Seen.row(fields) => resume fields * 10
    print(done)
    print(try await total('a,b\\n1,2\\n3,4'))
    for text in ['a\\nb', 'a\\nb"']:
        let started = try worker.spawn(in_worker, text)
        print(try await worker.join(started))
    return Ok(None)
"""
    expected = (
        "[2, 2]\nOk(30)\n4\nOk([{a: b}])\n"
        "Err(CsvError { message: line 2, column 2: a quote inside a field that does not start with one,"
        " line: 2, column: 2 })\n"
    )
    run_with_asan(tmp_path, source, expected)
