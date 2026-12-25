"""Native tests of the files, transactions and steps of std.data.sqlite, as in docs/examples/02-intermediate/30-sqlite.sl."""

from __future__ import annotations

import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, HANG_SECONDS, compile_program, run_program, run_with_asan

pytestmark = E2E_SKIP

HEAD = """
import std.files.fs as fs
import std.files.io as io
import std.data.sqlite as sqlite
import std.chrono.time as time

fn told[T](result: Result[T, sqlite.SqliteError]) -> string:
    return match result:
        Ok(value) => 'Ok'
        Err(error) => `{error.reason}: {error.message}`

"""


def main(body: str) -> str:
    lines = "\n".join(f"    {line}" if line else line for line in body.strip("\n").splitlines())
    return f"{HEAD}fn main() -> Result[None, Error]:\n{lines}\n    return Ok(None)\n"


def build(tmp_path: Path, body: str) -> Path:
    program = tmp_path / "program.sl"
    program.write_text(main(body))
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 0, result.stderr
    return tmp_path / "build/program"


def test_python_reads_what_sigil_writes_and_back(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    body = f"""
let db = try sqlite.open('{path}', wal=true)
try db.execute('CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, size REAL, data BLOB)')
let data: list[byte] = [byte(0), byte(200)]
try db.execute('INSERT INTO t (name, size, data) VALUES (?, ?, ?)', ['Zoë', 0.1, data])
print(db.last_id())
print(try db.query('PRAGMA journal_mode'))
"""
    result = run_program(tmp_path, main(body))
    assert result.stdout == "1\n[{journal_mode: wal}]\n", result.stderr
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT * FROM t").fetchall() == [(1, "Zoë", 0.1, b"\0\xc8")]
        db.execute("INSERT INTO t VALUES (?, ?, ?, ?)", (9, "x" * 70_000, -1e300, b""))
        db.commit()
    body = f"""
let db = try sqlite.open('{path}', mode=sqlite.OpenMode.Read)
print(try db.query('SELECT id, length(name) AS n, size, data FROM t'))
print(told(db.execute('DELETE FROM t')))
print(told(db.migrate(['CREATE TABLE x (y)'])))
let work = try db.begin()
print((try work.query('SELECT * FROM t')).len())
"""
    result = run_program(tmp_path, main(body))
    assert result.stdout == (
        "[{id: 1, n: 3, size: 0.1, data: [0, 200]}, {id: 9, n: 70000, size: -1e+300, data: []}]\n"
        "ReadOnly: attempt to write a readonly database\n"
        "ReadOnly: step 1: attempt to write a readonly database\n"
        "2\n"
    ), result.stderr


def test_what_cannot_be_opened(tmp_path: Path) -> None:
    (tmp_path / "text.db").write_text("This is no database, but a text that is long enough to have a header.\n" * 40)
    with closing(sqlite3.connect(tmp_path / "broken.db")) as db:
        db.execute("CREATE TABLE t (name TEXT)")
        db.executemany("INSERT INTO t VALUES (?)", [("x" * 500,)] * 200)
        db.commit()
    content = bytearray((tmp_path / "broken.db").read_bytes())
    content[4096 * 3 : 4096 * 6] = b"\xa5" * (4096 * 3)
    (tmp_path / "broken.db").write_bytes(content)
    body = f"""
print(told(sqlite.open('{tmp_path}/text.db')))
print(told(sqlite.open('{tmp_path}/missing.db', mode=sqlite.OpenMode.Write)))
print(told(sqlite.open('{tmp_path}/missing.db', mode=sqlite.OpenMode.Read)))
print(told(sqlite.open('{tmp_path}/no/folder.db')))
print(told(sqlite.open('')))
let db = try sqlite.open('{tmp_path}/broken.db')
print(told(db.query('SELECT count(name || 1) AS n FROM t')))
let named = try sqlite.open('file:{tmp_path.name}?mode=memory')
try named.execute('CREATE TABLE t (a)')
"""
    run_with_asan(
        tmp_path,
        main(body).replace(f"file:{tmp_path.name}", "file:/x"),
        f"NotADatabase: open '{tmp_path}/text.db': file is not a database\n"
        f"Other {{ code: 14 }}: open '{tmp_path}/missing.db': No such file or directory\n"
        f"Other {{ code: 14 }}: open '{tmp_path}/missing.db': No such file or directory\n"
        f"Other {{ code: 14 }}: open '{tmp_path}/no/folder.db': No such file or directory\n"
        "Other { code: 14 }: open '': no file can have this name\n"
        "NotADatabase: database disk image is malformed\n",
        exit_code=1,
    )


def test_the_sql_cannot_leave_the_database(tmp_path: Path) -> None:
    refused = [
        f"ATTACH `{tmp_path}/other.db` AS o",
        f"VACUUM INTO `{tmp_path}/copy.db`",
        "DETACH main",
        "BEGIN",
        "COMMIT",
        "ROLLBACK",
        "SAVEPOINT s",
        "PRAGMA foreign_keys = OFF",
        "PRAGMA writable_schema = ON",
        "PRAGMA temp_store_directory = `/`",
        "UPDATE sqlite_schema SET sql = `x`",
        "SELECT load_extension(`x`)",
    ]
    allowed = [
        "VACUUM",
        "PRAGMA foreign_keys",
        "PRAGMA table_info(t)",
        "SELECT name FROM pragma_table_info(`t`)",
        "CREATE VIRTUAL TABLE f USING fts5(a)",
        "INSERT INTO f VALUES (`one two`)",
        "SELECT * FROM f WHERE f MATCH `two`",
        "CREATE TEMP TABLE other (a)",
        "ANALYZE",
        "REINDEX",
    ]
    listed = ", ".join("'" + sql.replace("`", "\\'") + "'" for sql in refused + allowed)
    body = f"""
let db = try sqlite.open('{tmp_path}/main.db')
try db.execute('CREATE TABLE t (a)')
for sql in [{listed}]:
    print(told(db.execute(sql)))
"""
    result = run_program(tmp_path, main(body))
    lines = result.stdout.splitlines()
    assert lines[: len(refused)] == [
        "Sql: ATTACH and VACUUM INTO are not allowed",
        "Sql: ATTACH and VACUUM INTO are not allowed",
        "Sql: DETACH is not allowed",
        *["Sql: use begin(), commit() and rollback() for a transaction"] * 3,
        "Sql: SAVEPOINT is not allowed",
        *["Sql: this PRAGMA is not allowed"] * 3,
        "Sql: table sqlite_master may not be modified",
        "Sql: not authorized",
    ], result.stderr
    assert lines[len(refused) :] == ["Ok"] * len(allowed)
    assert sorted(path.name for path in tmp_path.glob("*.db")) == ["main.db"]


def test_transactions(tmp_path: Path) -> None:
    body = """
let db = try sqlite.open(':memory:')
try db.migrate(['CREATE TABLE a (id INTEGER PRIMARY KEY); CREATE TABLE b (a REFERENCES a)'])
if true:
    let dropped = try db.begin()
    try dropped.execute('INSERT INTO a VALUES (1)')
    for sql in ['INSERT INTO a VALUES (2)', 'SELECT 1']:
        print(told(db.execute(sql)))
    print(told(db.begin()))
    print(told(db.migrate(['', ''])))
print(try db.query('SELECT count(*) AS n FROM a'))
let kept = try db.begin()
try kept.execute('INSERT INTO a VALUES (1)')
print(kept.last_id())
try kept.commit()
print(told(kept.commit()))
print(told(kept.query('SELECT 1')))
let undone = try db.begin()
try undone.execute('DELETE FROM a')
print(told(undone.execute('INSERT INTO b VALUES (5)')))
let rows = try undone.rows('SELECT 1 AS n')
try undone.rollback()
print(told(kept.query('SELECT 1')))
print(told(undone.execute('SELECT 1')))
print(try db.query('SELECT count(*) AS n FROM a'))
let lost = try db.begin()
try db.close()
print(told(lost.commit()))
"""
    run_with_asan(
        tmp_path,
        main(body),
        "Busy: a transaction is open: use its methods until it ends\n"
        * 4
        + "[{n: 0}]\n1\nClosed: the transaction has ended\nClosed: the transaction has ended\n"
        "Constraint: FOREIGN KEY constraint failed\n"
        "Closed: the transaction has ended\nClosed: the transaction has ended\n[{n: 1}]\n"
        "Closed: the database is closed\n",
    )


def test_steps_run_once_and_a_failed_one_leaves_nothing(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    first = "CREATE TABLE a (id INTEGER PRIMARY KEY, t TEXT); INSERT INTO a (t) VALUES (`x`); -- done"
    second = "CREATE TABLE b (a REFERENCES a); INSERT INTO b VALUES (1)"
    # The table that others refer to is replaced, as SQLite advises for a change that ALTER cannot do.
    third = "CREATE TABLE n (id INTEGER PRIMARY KEY); INSERT INTO n SELECT id FROM a; DROP TABLE a; ALTER TABLE n RENAME TO a"
    broken = "CREATE TABLE c (d); INSERT INTO missing VALUES (1)"
    orphan = "INSERT INTO b VALUES (77)"

    def steps(*texts: str) -> str:
        return "[" + ", ".join("'" + text.replace("`", "\\'") + "'" for text in texts) + "]"

    body = f"""
# ASan runs the program a second time.
let _ = fs.remove('{path}')
let db = try sqlite.open('{path}')
try db.migrate({steps(first)})
print(told(db.migrate({steps(first, second, broken)})))
print(told(db.migrate({steps(first, second, orphan)})))
print(told(db.migrate({steps(first, second, "COMMIT")})))
print(told(db.execute('INSERT INTO b VALUES (77)')))
print(told(db.migrate({steps(first, second, third)})))
print(told(db.migrate({steps(first, second, third)})))
print(told(db.migrate({steps(first)})))
print(told(db.execute('INSERT INTO b VALUES (77)')))
"""
    run_with_asan(
        tmp_path,
        main(body),
        "Sql: step 3: no such table: missing\n"
        "Constraint: step 3: a row of 'b' refers to no row of 'a'\n"
        "Sql: step 3: use begin(), commit() and rollback() for a transaction\n"
        "Constraint: FOREIGN KEY constraint failed\n"
        "Ok\nOk\n"
        "Other { code: 1 }: the database has had 3 steps, but this program knows only 1\n"
        "Constraint: FOREIGN KEY constraint failed\n",
    )
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (3,)
        assert db.execute("SELECT name FROM sqlite_schema ORDER BY name").fetchall() == [("a",), ("b",)]
        assert db.execute("SELECT a.id, b.a FROM a, b").fetchall() == [(1, 1)]


def test_two_programs_write_at_once(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    program = build(
        tmp_path,
        f"""
let db = try sqlite.open('{path}', timeout=time.seconds(60))
try db.migrate(['CREATE TABLE t (n INTEGER)', 'INSERT INTO t VALUES (0)'])
for _ in 0..50:
    let work = try db.begin()
    for row in try work.query('SELECT n FROM t'):
        try work.execute('UPDATE t SET n = ? + 1', [row.get('n')])
    try work.commit()
""",
    )
    running = [subprocess.Popen([program], stderr=subprocess.PIPE, text=True) for _ in range(3)]
    assert [(each.communicate(timeout=HANG_SECONDS)[1], each.returncode) for each in running] == [("", 0)] * 3
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT n FROM t").fetchall() == [(150,)]


def test_a_locked_file_is_busy_after_the_timeout(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("CREATE TABLE t (n)")
        db.execute("BEGIN IMMEDIATE")
        body = f"""
let db = try sqlite.open('{path}', timeout=time.milliseconds(120))
let began = time.monotonic()
print(told(db.execute('INSERT INTO t VALUES (1)')))
let waited = began.elapsed().milliseconds()
print(waited >= 119.0 and waited < 5000.0)
print(told(db.begin()))
print(try db.query('SELECT * FROM t'))
"""
        result = run_program(tmp_path, main(body))
    assert result.stdout == "Busy: database is locked\ntrue\nBusy: database is locked\n[]\n", result.stderr


def test_the_change_to_a_log_waits_for_the_writer_of_another_program(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    program = build(tmp_path, f"let db = try sqlite.open('{path}', wal=true)\nprint(try db.query('SELECT n FROM t'))\n")
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("CREATE TABLE t (n)")
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO t VALUES (1)")
        with subprocess.Popen([program], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as running:
            with pytest.raises(subprocess.TimeoutExpired):
                running.wait(1)
            db.execute("COMMIT")
            assert running.communicate(timeout=HANG_SECONDS) == ("[{n: 1}]\n", "")


@pytest.mark.parametrize("wal", ["false", "true"])
def test_a_program_that_is_killed_leaves_no_part_of_a_transaction(tmp_path: Path, wal: str) -> None:
    path = tmp_path / "app.db"
    program = build(
        tmp_path,
        f"""
let db = try sqlite.open('{path}', wal={wal})
try db.migrate(['CREATE TABLE t (n INTEGER)', 'INSERT INTO t VALUES (1)'])
let work = try db.begin()
# More than the cache of SQLite holds, so that the file has a part of the change.
try work.execute('WITH RECURSIVE n(x) AS (SELECT 2 UNION ALL SELECT x + 1 FROM n WHERE x < 900000) INSERT INTO t SELECT x FROM n')
try io.stdout().write('ready')
try io.stdout().flush()
let _ = input()
""",
    )
    with subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as running:
        assert running.stdout is not None
        ready = running.stdout.read(5)
        running.kill()
    assert ready == "ready"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT n FROM t").fetchall() == [(1,)]
