"""Exercise SQLite values and parameter binding through the standalone compiler."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


SQLITE_RUNTIME = RuntimeParts(sqlite=True, async_runtime=True, event_loop=True, environment=True, generators=True)


@pytest.mark.e2e
def test_native_sqlite_binds_values_and_preserves_sqlite_types(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.data.sqlite as sqlite
from std.data.sqlite import FromRow, Row, Value

class Note:
    pub body: string

    fn new(body: string):
        self.body = body

    pub static fn from_row(row: Row) -> Result[Note, sqlite.SqliteError]:
        return Ok(Note(`{row.get('body')}`))

fn show(row: Row, key: string) -> None:
    let value: Value = row.get(key)
    print(value)

fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    try db.execute('CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT, valid INTEGER, data BLOB)')
    let body = `it's literal text; two clauses`
    let data: list[byte] = [byte(0), byte(255)]
    try db.execute('INSERT INTO notes (body, valid, data) VALUES (?, ?, ?)', [body, true, data])
    let rows = try db.query('SELECT id, body, valid, NULL AS missing, data FROM notes WHERE body = :body', {'body': body})
    let row = rows.get(0)
    show(row, 'id')
    show(row, 'body')
    show(row, 'valid')
    show(row, 'missing')
    show(row, 'data')
    let notes = try db.query_as[Note]('SELECT body FROM notes')
    print(notes.get(0).body)
    for row in try db.rows('SELECT 8 AS n UNION ALL SELECT 9 AS n'):
        show(row, 'n')
    match db.query(`SELECT CAST(x'FF' AS TEXT) AS bad`):
        Ok(_) => print('unexpected text')
        Err(error) => print(error.message)
    try db.close()
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=SQLITE_RUNTIME)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "1\nit's literal text; two clauses\n1\nNone\n[0, 255]\n"
        "it's literal text; two clauses\n8\n9\nthe column 'bad' has a text that is not UTF-8\n",
        "",
    )


@pytest.mark.e2e
def test_native_sqlite_async_iterates_result_batches(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.data.sqlite as sqlite

async fn main() -> Result[None, Error]:
    let db = try await sqlite.connect(':memory:')
    let transaction = try await db.begin()
    try await transaction.execute('CREATE TABLE items (name TEXT)')
    let populate = 'WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < 101) INSERT INTO items SELECT ? FROM seq'
    try await transaction.execute(populate, ['a'])
    try await transaction.execute('INSERT INTO items VALUES (?)', ['b'])
    try await transaction.commit()
    let found = try await db.rows('SELECT name FROM items ORDER BY name')
    let first = try await found.next()
    print(first)
    let count = 1
    loop true:
        let row = try await found.next()
        if row is None:
            break
        count += 1
        if count == 102:
            print(row)
    print(count)
    print((try await found.next()) is None)
    try await db.close()
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=SQLITE_RUNTIME)
    assert (result.returncode, result.stdout, result.stderr) == (0, "{name: a}\n{name: b}\n102\ntrue\n", "")
