# `std.data.sqlite`: SQLite

**Status: implemented.**

SQLite is a database in a single file, without a server. Phones, browsers, and many websites keep
their data in it.

```sigil
import std.data.sqlite as sqlite
from std.data.sqlite import FromRow

@derive(FromRow)
record User:
    id: int64
    name: string
    email: Option[string]

fn main() -> Result[None, Error]:
    let db = try sqlite.open('app.db')
    try db.execute('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT, email TEXT)')
    try db.execute('INSERT INTO users (name, email) VALUES (?, ?)', ['Ana', None])

    for user in try db.query_as[User]('SELECT * FROM users WHERE name = ?', ['Ana']):
        print(`{user.id} {user.name}`)

    for row in try db.query('SELECT count(*) AS total FROM users'):
        print(row.get('total'))
    return Ok(None)
```

The first run prints `1 Ana` and `1`. Complete program:
[`30-sqlite.sl`](../../../examples/02-intermediate/30-sqlite.sl).

A program with this module needs the SQLite library of the system, 3.37 or later, and libuv; see
[Install](../../getting-started.md#install). Other programs do not.

## Opening

```text
fn open(path: string, mode: OpenMode = OpenMode.Create, timeout: Duration = time.seconds(5), wal: bool = false)
    -> Result[Database, SqliteError]
```

- `mode` is `OpenMode.Create`, `OpenMode.Write` for a file that has to be there, or
  `OpenMode.Read`. The path `':memory:'` is a database without a file.
- `timeout` is how long a call waits while another program writes. After it, the reason of the
  error is `Busy`.
- `wal=true` lets others read while one writes. Turn it on for a server, or whenever several
  programs use the file at once. It adds two files next to the database, and it is wrong for a
  folder in the network. The file stays in this mode.

These are always on: foreign keys are checked, and the file cannot run code or change the inner
tables of SQLite. `ATTACH`, extensions, and the `PRAGMA`s that change a setting are errors. So a
file from a stranger is safe to open.

## `Database`

| Method | Result |
|---|---|
| `execute(sql, values=[])` | `int64`: how many rows it changed |
| `query(sql, values=[])` | `list[Row]`, where a `Row` is a `map[string, Value]` |
| `query_as[T](sql, values=[])` | `list[T]`, for a record with `@derive(FromRow)` |
| `rows(sql, values=[])` | an `Iterator[Row]`, which has one row at a time in memory |
| `last_id()` | `int64`: the `id` of the last row that was inserted |

```text
fn begin() -> Result[Transaction, SqliteError]
fn migrate(steps: list[string]) -> Result[None, SqliteError]
fn close() -> Result[None, SqliteError]
```

- `begin` starts a [`Transaction`](#transactions), and `migrate` brings the tables
  [up to date](#changing-the-tables-later).
- `close` closes the file. It also happens when nothing refers to the database.

All of them give a `Result` with a [`SqliteError`](#errors), except `last_id`.

`rows` gives an error of the SQL at once. An error at a later row, such as a file that is broken in
the middle, ends the iterator with a `PipelineError`, whose `code` is `sqlite`. A name that two
columns have is an error in `query` and `rows`: write `SELECT a.id AS a_id, b.id AS b_id`.

## Values

| SQLite | Sigil |
|---|---|
| `INTEGER` | `int64` |
| `REAL` | `float64` |
| `TEXT` | `string` |
| `BLOB` | `list[byte]` |
| `NULL` | `None` |

`Value` is the union of them, and [`match`](../../02-intermediate/07-match.md) finds the type:

```sigil
match row.get('total'):
    None => print('nothing')
    number: int64 => print(number)
    real: float64 => print(real)
    text: string => print(text)
    data: list[byte] => print(data.len())
```

**Values never go into the text of the SQL.** Each `?` takes the next item of the list, and `:name`
takes the item of a map: `db.query('... WHERE id = :id', {'id': 7})`. So a name like `'; DROP TABLE
users` is only a strange name. Too few or too many values are an error. A `bool` is stored as 0
or 1.

When the SQL is a template with a value in it, as in `` db.query(`... WHERE id = {id}`) ``, [`sigil
lint`](../../tools/linting.md) reports [`sql-template`](../../tools/linting.md#rules). The name of a table
or a column cannot be a `?`: choose it from a list of your own.

## Records

`@derive(FromRow)` fills the fields of a record from the columns with the same names. A field can
have the type `int64`, `int32`, `int8`, `byte`, `float64`, `float32`, `bool`, `string`, or
`list[byte]`, a [refinement type](../../04-expert/15-refinement-types.md) of one of them, an
[enum](../../03-advanced/08-enums.md) whose variants have no fields, or an `Option` of these.

- A value that does not fit its field, or a column that is missing, is an error with the name of the
  column: `the column 'port' has NULL, which is not an int32`.
- An enum is a `TEXT` with the name of its variant. Write it with `string(level)`.
- A missing column gives a field its default when the declaration has one.
- A column without a field is ignored.
- A field needs a type, and the record can have no type parameters.

A class can follow the protocol `FromRow` with a method of its own: `static fn from_row(row: Row) -> Result[Self, SqliteError]`.

## Transactions

```sigil
let work = try db.begin()
try work.execute('UPDATE accounts SET cents = cents - ? WHERE id = ?', [500, 1])
try work.execute('UPDATE accounts SET cents = cents + ? WHERE id = ?', [500, 2])
try work.commit()
```

```text
fn commit() -> Result[None, SqliteError]
fn rollback() -> Result[None, SqliteError]
```

A `Transaction` also has `execute`, `query`, `query_as`, `rows`, and `last_id`. When it goes away without a `commit`, as after an error in the middle, everything is
undone. While it is open, the methods of `db` itself give the error `Busy`, so that no change is
outside by mistake. After its end, its own methods give the error `Closed`.

Many small changes are much faster in one transaction, because each one alone waits for the disk.

`BEGIN`, `COMMIT`, `ROLLBACK`, and `SAVEPOINT` in the SQL are errors.

## Changing the tables later

```sigil
try db.migrate([
    'CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)',
    'ALTER TABLE users ADD COLUMN email TEXT',
])
```

Each step runs once for each database, in its order, and the database remembers how many it has
had, in its `user_version`. If a step fails, nothing of it stays, and the steps before it do. Add new
steps at the end, and never change old ones. A database that has had more steps than the list has
is an error, because a newer version of the program made it.

A step can have several statements; everywhere else, a second statement is an error. The foreign keys
are checked at the end of a step, so it can replace a table that others refer to.

## In async code

The calls wait for the disk, so [async code](../../04-expert/02-async.md) uses `connect`, which takes the
arguments of `open`. Its `AsyncDatabase` has the same methods with an `await`:

```sigil
import std.data.sqlite as sqlite

async fn main() -> Result[None, Error]:
    let db = try await sqlite.connect('app.db')
    let rows = try await db.rows('SELECT name FROM users')
    loop true:
        let row = try await rows.next()
        if row is None:
            break
        print(row)
    return Ok(None)
```

```text
async fn begin() -> Result[AsyncTransaction, SqliteError]
async fn migrate(steps: list[string]) -> Result[None, SqliteError]
async fn close() -> Result[None, SqliteError]
async fn commit() -> Result[None, SqliteError]
async fn rollback() -> Result[None, SqliteError]
async fn next() -> Result[Option[Row], SqliteError]
```

- The work runs in the threads that async files use, one call after the other for each connection.
  Give each [worker](../concurrent/worker.md) a connection of its own.
- A cancelled call is interrupted. When it was a change inside a transaction, SQLite can undo the
  whole transaction, and the next call of it gives the error `Closed`.
- `begin` gives an `AsyncTransaction`. `rows` gives an `AsyncRows`, whose `next()` is `None` after the
  last row.
- `last_id()` needs no `await`.

[`21k-async-sqlite.sl`](../../../examples/04-expert/21k-async-sqlite.sl) has all of this.

## Errors

A `SqliteError` has a `message` and a `reason`. The message never shows the values of the list or
the map.

| `SqliteReason` | Meaning |
|---|---|
| `Busy` | another program had the lock until the timeout, or a transaction of this database is open |
| `Constraint` | a rule of a table, such as two rows with one key |
| `NotADatabase` | another kind of file, or a broken one |
| `ReadOnly` | a change with `OpenMode.Read`, or in a file that cannot be written |
| `Sql` | a mistake in the SQL, or a statement that is not allowed |
| `Value` | a value that does not fit, or a wrong number of them |
| `Closed` | the database is closed, or the transaction has ended |
| `Other { code: int32 }` | the rest, with the [code of SQLite](https://www.sqlite.org/rescode.html), such as a file that is not there |

[Standard library](../README.md)

Designed in: [SEP-078: SQLite](../../../proposals/078-sqlite.md).
