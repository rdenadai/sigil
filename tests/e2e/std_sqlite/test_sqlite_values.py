"""Native tests of the values and statements of std.data.sqlite, the feature of docs/examples/02-intermediate/30-sqlite.sl."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

MATCH = """
fn told[T](result: Result[T, sqlite.SqliteError]) -> string:
    return match result:
        Ok(value) => 'Ok'
        Err(error) => `{error.reason}: {error.message}`
"""


def test_every_type_goes_in_and_comes_back(tmp_path: Path) -> None:
    source = """
    import std.formats.encoding as encoding
    import std.data.sqlite as sqlite

    fn main() -> Result[None, Error]:
        let db = try sqlite.open(':memory:')
        try db.execute('CREATE TABLE t (v)')
        let data: list[byte] = [b'a', byte(0), byte(255)]
        let nothing: list[byte] = []
        let zero = encoding.from_utf8_lossy([byte(0)])
        let small: int32 = -5
        let low: int64 = -9223372036854775807
        print(try db.execute('INSERT INTO t VALUES (?), (?), (?), (?), (?)', [low - 1, small, 2.5, true, None]))
        let sql = 'INSERT INTO t VALUES (?), (?), (?), (?), (?)'
        print(try db.execute(sql, [`ação "x" 'y' {zero} z`, '', '\\'; DROP TABLE t; --', data, nothing]))
        for row in try db.query('SELECT v, typeof(v) AS kind, length(v) AS size FROM t'):
            print(row)
        let row = (try db.query('SELECT v AS inner FROM t WHERE v = ?', ['\\'; DROP TABLE t; --'])).get(0)
        let again = try db.query('SELECT count(*) AS n FROM t WHERE v = :inner', row)
        print(again.get(0).get('n'))
        return Ok(None)
    """
    run_with_asan(
        tmp_path,
        source,
        "5\n5\n"
        "{v: -9223372036854775808, kind: integer, size: 20}\n"
        "{v: -5, kind: integer, size: 2}\n"
        "{v: 2.5, kind: real, size: 3}\n"
        "{v: 1, kind: integer, size: 1}\n"
        "{v: None, kind: null, size: None}\n"
        "{v: ação \"x\" 'y' \0 z, kind: text, size: 13}\n"
        "{v: , kind: text, size: 0}\n"
        "{v: '; DROP TABLE t; --, kind: text, size: 19}\n"
        "{v: [97, 0, 255], kind: blob, size: 3}\n"
        "{v: [], kind: blob, size: 0}\n"
        "1\n",
    )


def test_values_that_do_not_match_the_sql_are_errors_that_do_not_show_them(tmp_path: Path) -> None:
    source = f"""
import std.formats.encoding as encoding
import std.data.sqlite as sqlite
{MATCH}
fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    try db.execute('CREATE TABLE t (a INTEGER PRIMARY KEY, b TEXT UNIQUE) STRICT')
    print(told(db.execute('INSERT INTO t VALUES (?, ?)', ['secret'])))
    print(told(db.execute('INSERT INTO t VALUES (?, 1)', ['secret', 2])))
    print(told(db.execute('INSERT INTO t VALUES (:a, :b)', ['secret', 2])))
    print(told(db.execute('INSERT INTO t VALUES (:a, :b)')))
    print(told(db.execute('INSERT INTO t VALUES (:a, :b)', {{'a': 'secret'}})))
    print(told(db.execute('INSERT INTO t VALUES (:a, :b)', {{'a': 1, 'b': 'x', 'c': 'secret'}})))
    print(told(db.execute('INSERT INTO t VALUES (?, ?)', {{'a': 1, 'b': 'secret'}})))
    print(told(db.execute('INSERT INTO t VALUES (?, ?)', ['secret', 'x'])))
    print(told(db.execute('INSERT INTO t VALUES (@a, $b)', {{'a': 1, 'b': 'secret'}})))
    print(told(db.execute('INSERT INTO t VALUES (?, ?)', [2, 'secret'])))
    print(told(db.execute('SELEC 1')))
    print(told(db.execute('SELECT 1; SELECT 2')))
    print(told(db.execute('SELECT 1; -- a comment')))
    print(told(db.execute('')))
    print(told(db.execute(`SELECT 1{{encoding.from_utf8_lossy([byte(0)])}} DROP`)))
    print(told(db.query('SELECT 1 AS a, 2 AS a')))
    print(try db.query('SELECT * FROM t'))
    print(try db.execute('UPDATE t SET b = b WHERE a = 77'))
    print(try db.execute('CREATE TABLE other (x)'))
    return Ok(None)
"""
    run_with_asan(
        tmp_path,
        source,
        "Value: the SQL takes 2 values, but the list has 1\n"
        "Value: the SQL takes 1 value, but the list has 2\n"
        "Value: ':a' takes its value from a map\n"
        "Value: there is no value for ':a'\n"
        "Value: there is no value for ':b'\n"
        "Value: the SQL has no ':c'\n"
        "Value: a '?' takes its value from a list\n"
        "Value: datatype mismatch\n"
        "Ok\n"
        "Constraint: UNIQUE constraint failed: t.b\n"
        'Sql: near "SELEC": syntax error\n'
        "Sql: only one statement can run at a time\n"
        "Ok\n"
        "Sql: there is no SQL statement\n"
        "Sql: the SQL has the character 0\n"
        "Sql: two columns have the name 'a': give one another with AS\n"
        "[{a: 1, b: secret}]\n0\n0\n",
    )


def test_rows_become_records(tmp_path: Path) -> None:
    columns = {"name": "'a'", "port": "80", "old": "NULL", "ok": "1", "load": "2", "small": "-128", "key": "x'00'"}
    broken = [("port", "NULL"), ("port", "0"), ("port", "4294967296"), ("old", "-1"), ("ok", "7"), ("name", "1.5")]
    broken += [("small", "128"), ("load", "x'00'")]
    wrong = [
        "`SELECT " + ", ".join(f"{value} AS {name}" for name, value in {**columns, changed: other}.items()) + "`"
        for changed, other in broken
    ]
    source = f"""
import std.data.sqlite as sqlite
from std.data.sqlite import FromRow

type Port = int32 where value > 0

@derive(FromRow)
record Server:
    name: string
    port: Port
    old: Option[Port]
    ok: bool
    load: float64
    small: Option[int8]
    key: list[byte]
    note: string = 'none'

class Named:
    text: string

    fn new(text: string):
        self.text = text

    pub static fn from_row(row: sqlite.Row) -> Result[Named, sqlite.SqliteError]:
        return Ok(Named(`{{row.get('name')}}!`))
{MATCH}
fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    let whole = `SELECT 'a' AS name, 80 AS port, NULL AS old, 1 AS ok, 2 AS load, -128 AS small, x'00' AS key, 9 AS more`
    print(try db.query_as[Server](whole))
    print(try db.query_as[Server](`{{whole}}, 'n' AS note`))
    print((try db.query_as[Named](whole)).get(0).text)
    for sql in [{", ".join(wrong)}]:
        print(told(db.query_as[Server](sql)))
    print(told(db.query_as[Server]('SELECT 1 AS name')))
    print(told(db.query_as[Server](whole.replace(', NULL AS old', ''))))
    return Ok(None)
"""
    run_with_asan(
        tmp_path,
        source,
        "[Server { name: a, port: 80, old: None, ok: true, load: 2, small: -128, key: [0], note: none }]\n"
        "[Server { name: a, port: 80, old: None, ok: true, load: 2, small: -128, key: [0], note: n }]\n"
        "a!\n"
        "Value: the column 'port' has NULL, which is not an int32\n"
        "Value: the column 'port' breaks a condition of Port: requires value > 0\n"
        "Value: the column 'port' has a number out of the range of an int32\n"
        "Value: the column 'old' breaks a condition of Port: requires value > 0\n"
        "Value: the column 'ok' has a number out of the range of a bool\n"
        "Value: the column 'name' has a REAL, which is not a string\n"
        "Value: the column 'small' has a number out of the range of an int8\n"
        "Value: the column 'load' has a BLOB, which is not a float64\n"
        "Value: the column 'name' has an INTEGER, which is not a string\n"
        "Value: the column 'old' is missing\n",
    )


def test_a_text_that_is_not_utf8_names_its_column(tmp_path: Path) -> None:
    with sqlite3.connect(tmp_path / "bad.db") as db:
        db.execute("CREATE TABLE t (name TEXT)")
        db.execute("INSERT INTO t VALUES (CAST(x'ff61' AS TEXT))")
    db.close()
    source = f"""
import std.data.sqlite as sqlite
{MATCH}
fn main() -> Result[None, Error]:
    let db = try sqlite.open('{tmp_path}/bad.db', mode=sqlite.OpenMode.Read)
    print(told(db.query('SELECT name FROM t')))
    return Ok(None)
"""
    result = run_program(tmp_path, source)
    assert result.stdout == "Value: the column 'name' has a text that is not UTF-8\n", result.stderr


def test_many_statements_and_nested_rows(tmp_path: Path) -> None:
    source = """
    import std.data.sqlite as sqlite

    fn first(db: sqlite.Database) -> Result[Option[int64], Error]:
        for row in try db.rows('SELECT n FROM numbers ORDER BY n'):
            let n = row.get('n')
            if n is int64:
                return Ok(n)
        return Ok(None)

    fn main() -> Result[None, Error]:
        let db = try sqlite.open(':memory:')
        try db.execute('CREATE TABLE numbers (n INTEGER)')
        for n in 1..200:
            try db.execute(`INSERT INTO numbers SELECT ? WHERE {n} = {n}`, [n])
        print(try first(db))
        let same: int64 = 0
        for outer in try db.rows('SELECT n FROM numbers WHERE n < 40'):
            for inner in try db.rows('SELECT n FROM numbers WHERE n < 40'):
                if inner.get('n') == outer.get('n'):
                    same += 1
        print(same)
        let left = try db.rows('SELECT n FROM numbers')
        try db.execute('DELETE FROM numbers')
        print(try db.query('SELECT count(*) AS n FROM numbers'))
        return Ok(None)
    """
    run_with_asan(tmp_path, source, "1\n39\n[{n: 0}]\n")


def test_rows_end_with_an_error_after_close(tmp_path: Path) -> None:
    source = """
    import std.data.sqlite as sqlite

    fn main() -> Result[None, Error]:
        let db = try sqlite.open(':memory:')
        let rows = try db.rows('SELECT 1 AS n UNION ALL SELECT 2')
        try db.close()
        try db.close()
        for row in rows:
            print(row)
        return Ok(None)
    """
    result = run_program(tmp_path, source)
    assert result.returncode == 1
    assert result.stdout == "{n: 1}\n"
    assert "the database is closed" in result.stderr


def test_an_enum_is_the_name_of_its_variant(tmp_path: Path) -> None:
    source = """
    import std.data.sqlite as sqlite
    from std.data.sqlite import FromRow

    enum Level:
        Info
        Debug

    @derive(FromRow)
    record Entry:
        level: Level
        next: Option[Level]
        last: Level = Level.Debug

    fn show(db: sqlite.Database, first: sqlite.Value, second: sqlite.Value) -> None:
        match db.query_as[Entry]('SELECT ? AS level, ? AS next', [first, second]):
            Ok(rows) => print(rows)
            Err(error) => print(error.message)

    fn main() -> Result[None, Error]:
        let db = try sqlite.open(':memory:')
        show(db, 'Info', None)
        show(db, string(Level.Debug), 'Info')
        show(db, 'info', None)
        show(db, 'Info', 7)
        show(db, None, None)
        return Ok(None)
    """
    names = "which is not one of 'Info', 'Debug'"
    run_with_asan(
        tmp_path,
        source,
        "[Entry { level: Info, next: None, last: Debug }]\n[Entry { level: Debug, next: Info, last: Debug }]\n"
        f"the column 'level' has a TEXT, {names}\nthe column 'next' has an INTEGER, {names}\n"
        f"the column 'level' has NULL, {names}\n",
    )


def test_cached_rows_follow_the_schema_after_reprepare(tmp_path: Path) -> None:
    source = """
    import std.data.sqlite as sqlite

    fn show(db: sqlite.Database) -> Result[None, Error]:
        for row in try db.rows('SELECT * FROM items ORDER BY x'):
            print(row)
        return Ok(None)

    fn main() -> Result[None, Error]:
        let db = try sqlite.open(':memory:')
        try db.execute('CREATE TABLE items (x INTEGER)')
        try db.execute('INSERT INTO items VALUES (1), (2)')
        try show(db)
        try db.execute('ALTER TABLE items ADD COLUMN y INTEGER DEFAULT 22')
        try show(db)
        try db.execute('ALTER TABLE items RENAME COLUMN y TO z')
        try show(db)
        return Ok(None)
    """
    run_with_asan(tmp_path, source, "{x: 1}\n{x: 2}\n{x: 1, y: 22}\n{x: 2, y: 22}\n{x: 1, z: 22}\n{x: 2, z: 22}\n")
