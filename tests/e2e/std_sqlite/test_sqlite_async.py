"""Native tests of `sqlite.connect`, the async form of docs/examples/04-expert/21k-async-sqlite.sl."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan
from tests.e2e.workers.programs import run_with_tsan

pytestmark = E2E_SKIP

HEAD = """
import std.files.io as io
import std.data.sqlite as sqlite
import std.chrono.time as time
from std.data.sqlite import FromRow

const NUMBERS: string = 'WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < ?) SELECT x FROM n'
# It would take hours.
const ENDLESS: string = 'WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) AS c FROM n'

@derive(FromRow)
record User:
    id: int64
    name: string

fn told[T](result: Result[T, sqlite.SqliteError]) -> string:
    return match result:
        Ok(value) => 'Ok'
        Err(error) => `{error.reason}: {error.message}`

"""


def main(body: str) -> str:
    lines = "\n".join(f"    {line}" if line else line for line in body.strip("\n").splitlines())
    return f"{HEAD}async fn main() -> Result[None, Error]:\n{lines}\n    return Ok(None)\n"


def test_calls_run_in_order_on_one_connection(tmp_path: Path) -> None:
    body = """
let db = try await sqlite.connect(':memory:')
try await db.migrate(['CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)'])
let running: list[Task[Result[int64, sqlite.SqliteError]]] = []
for number in 0..20:
    running.append(spawn(db.execute('INSERT INTO users (name) VALUES (?)', [`user {number}`])))
print(try await db.query('SELECT count(*) AS n, group_concat(id) = group_concat(substr(name, 6) + 1) AS same FROM users'))
for task in running:
    print(told(await task))
print(db.last_id())
print(try await db.query_as[User]('SELECT * FROM users WHERE id = :id', {'id': 7}))
let rows = try await db.rows(NUMBERS, [250])
let total: int64 = 0
loop true:
    match (try await rows.next()):
        None => break
        row: sqlite.Row => total += 1
print(total)
print(try await rows.next())
print(told(await db.execute('SELECT ?')))
try await db.close()
print(told(await db.query('SELECT 1')))
"""
    body = body.replace(
        """    match (try await rows.next()):
        None => break
        row: sqlite.Row => total += 1
""",
        """    let row = try await rows.next()
    if row is None:
        break
    total += 1
""",
    )
    expected = (
        "[{n: 20, same: 1}]\n" + "Ok\n" * 20 + "20\n[User { id: 7, name: user 6 }]\n250\nNone\n"
        "Value: the SQL takes 1 value, but the list has 0\nClosed: the database is closed\n"
    )
    run_with_asan(tmp_path, main(body), expected)
    run_with_tsan(tmp_path, expected)


def test_a_transaction_of_async_code(tmp_path: Path) -> None:
    body = """
let db = try await sqlite.connect(':memory:')
try await db.execute('CREATE TABLE t (n)')
if true:
    let dropped = try await db.begin()
    try await dropped.execute('INSERT INTO t VALUES (1)')
    print(told(await db.query('SELECT 1')))
print(try await db.query('SELECT count(*) AS n FROM t'))
let kept = try await db.begin()
try await kept.execute('INSERT INTO t VALUES (1)')
try await kept.commit()
let undone = try await db.begin()
try await undone.execute('DELETE FROM t')
let rows = try await undone.rows(NUMBERS, [300])
print(try await rows.next())
try await undone.rollback()
print(told(await undone.rollback()))
print(try await db.query('SELECT count(*) AS n FROM t'))
"""
    run_with_asan(
        tmp_path,
        main(body),
        "Busy: a transaction is open: use its methods until it ends\n[{n: 0}]\n{x: 1}\n"
        "Closed: the transaction has ended\n[{n: 1}]\n",
    )


def test_a_cancelled_call_stops(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    body = f"""
let db = try await sqlite.connect('{path}')
try await db.execute('CREATE TABLE IF NOT EXISTS t (n)')
try await db.execute('DELETE FROM t')
let slow = spawn(db.query(ENDLESS))
let waiting = spawn(db.execute('INSERT INTO t VALUES (1)'))
await time.sleep(time.milliseconds(50))
cancel(waiting)
cancel(slow)
print(try await db.query('SELECT count(*) AS n FROM t'))
let work = try await db.begin()
try await work.execute('INSERT INTO t VALUES (2)')
let writing = spawn(work.execute(`INSERT INTO t {{ENDLESS}}`))
await time.sleep(time.milliseconds(50))
cancel(writing)
print(told(await work.commit()))
print(try await db.query('SELECT count(*) AS n FROM t'))
let beginning = spawn(db.begin())
await time.sleep(time.milliseconds(0))
cancel(beginning)
print(told(await db.execute('INSERT INTO t VALUES (3)')))
"""
    expected = "[{n: 0}]\nClosed: the transaction has ended\n[{n: 0}]\nOk\n"
    run_with_asan(tmp_path, main(body), expected)
    run_with_tsan(tmp_path, expected)


def test_a_cancelled_call_does_not_wait_for_a_lock(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("CREATE TABLE t (n)")
        db.execute("BEGIN IMMEDIATE")
        body = f"""
let db = try await sqlite.connect('{path}', timeout=time.seconds(100))
let began = time.monotonic()
let blocked = spawn(db.execute('INSERT INTO t VALUES (1)'))
await time.sleep(time.milliseconds(50))
cancel(blocked)
print(try await db.query('SELECT * FROM t'))
print(began.elapsed().seconds() < 20.0)
"""
        result = run_program(tmp_path, main(body))
    assert result.stdout == "[]\ntrue\n", result.stderr


def test_a_database_that_outlives_the_loop(tmp_path: Path) -> None:
    source = """
import std.data.sqlite as sqlite

let kept: list[sqlite.AsyncDatabase] = []
let works: list[sqlite.AsyncTransaction] = []

async fn main() -> Result[None, Error]:
    let db = try await sqlite.connect(':memory:')
    works.append(try await db.begin())
    kept.append(db)
    print('end')
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "end\n")
