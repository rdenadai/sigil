---
sep: 078
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [databases]
depends-on: [061]
related: [063, 094]
---

# SQLite

> **Status:** implemented. Answers #345.

**Guide:** [`std.data.sqlite`](../lang/std/data/sqlite.md). **Example:** [`30-sqlite.sl`](../examples/02-intermediate/30-sqlite.sl).

## Motivation

A program that keeps data needs a database, and SQLite is one that is a single file and needs no
server. Phones, browsers, and many websites use it.

## Proposal

```sigil
import std.data.sqlite as sqlite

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

`FromRow` is imported from `std.data.sqlite` as well.

### `Database`

| Method | Result |
|---|---|
| `execute(sql, values=[])` | `int64`: how many rows it changed |
| `query(sql, values=[])` | `list[Row]`, where a `Row` is a `map[string, Value]` |
| `query_as[T](sql, values=[])` | `list[T]`, for a record with `@derive(FromRow)` |
| `rows(sql, values=[])` | an `Iterator[Row]`, which reads one row at a time. An error after the first row ends it with a `PipelineError` |
| `last_id()` | the `id` of the last row that was inserted |
| `begin()` | a `Transaction` |
| `migrate(steps)` | brings the tables up to date |
| `close()` | closes the file; it also happens when nothing refers to the database |

All of them give a `Result` with a `SqliteError`, except `last_id`.

### Values

| SQLite | Sigil |
|---|---|
| `INTEGER` | `int64` |
| `REAL` | `float64` |
| `TEXT` | `string` |
| `BLOB` | `list[byte]` |
| `NULL` | `None` |

`Value` is the union of them. A `bool` is stored as 0 or 1, and `query_as` reads it back into a
field of that type. A value that does not fit its field, or a column that is missing, is an error
with the name of the column. A missing column gives a field its default, when its declaration has
one, as in `FromJson`. A column without a field is ignored. Two columns with one name are an error,
because a `Row` could hold only one of them.

A field has one of the types above, a smaller number type, a refinement type of one of them, an enum
whose variants have no fields, or an `Option` of these. An enum is a `TEXT` with the name of the variant. The record has no type parameters.

**Values never go into the text of the SQL.** Each `?` takes the next item of the list, or `:name`
takes the item of a map: `db.query('... WHERE id = :id', {'id': 7})`. So a name like `'; DROP
TABLE users` is only a strange name. When `sql` is a template with a value in it, such as `` `...
WHERE id = {id}` ``, `sigil lint` gives the warning `sql-template`. The name of a table or a column cannot be a
`?`: choose it from a list of your own.

### Transactions

```sigil
let work = try db.begin()
try work.execute('UPDATE accounts SET cents = cents - ? WHERE id = ?', [500, 1])
try work.execute('UPDATE accounts SET cents = cents + ? WHERE id = ?', [500, 2])
try work.commit()
```

A `Transaction` has the methods of the database that read and write, `commit`, and `rollback`.
When it goes away without a `commit`, as after an error in the middle, everything is undone. While
it is open, the methods of `db` itself give the error `Busy`, so that no change is outside by
mistake. `BEGIN`, `COMMIT`, and `SAVEPOINT` in the SQL are errors: the module would not know of them.

### Changing the tables later

```sigil
try db.migrate([
    'CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)',
    'ALTER TABLE users ADD COLUMN email TEXT',
])
```

Each step runs once for each database, in its order, and the database remembers how many it has
had, in its `user_version`. A database with more steps than the list is an error. If a step fails, nothing of it stays. Add new steps at the end, and never change old ones. A
step can have several statements; everywhere else, a second statement is an error.

### Opening

`open(path, mode=OpenMode.Create, timeout=time.seconds(5), wal=false)`

- The enum `OpenMode` has `Create`, `Write` for a file that has to be there, and `Read`. The path
  `':memory:'` is a database without a file.
- `timeout` is how long a call waits while another program writes.
- `wal=true` lets others read while one writes. It adds two files next to the database, and is
  wrong for a folder in the network.

These are always on: foreign keys are checked, and the file cannot run code or change the inner
tables of SQLite (`defensive`, `trusted_schema=OFF`, no extensions, no `ATTACH`). So a file from a
stranger is safe to open.

### In async code

The calls wait for the disk, so async code uses `connect`, whose database has the same methods
with an `await`:

```sigil
let db = try await sqlite.connect('app.db')
let users = try await db.query_as[User]('SELECT * FROM users')
```

`rows` is the exception: an `Iterator` cannot wait, so it gives an `AsyncRows` with an async
`next()`, which is `None` after the last row.

The work runs in the threads that async files use, one call after the other for each connection. A
cancelled call is interrupted, also while it waits for a lock. Give each worker a connection of its own.

### `SqliteError`

It has a `message` and a `reason`: `Busy` after the timeout, `Constraint` for a rule of a table,
such as two rows with one key, `NotADatabase`, `ReadOnly`, `Sql` for a mistake in the SQL, `Value`
for one that does not fit, `Closed`, or `Other` with the code of SQLite. The message never shows the values.

## Implementation notes

- The SQLite of the system, 3.37 or later, linked with libuv only when a program imports the
  module. The
  installation guide and the CI name it next to libuv, and a build without it says what to
  install.
- Prepared statements are kept for each connection, 32 of them.
- `FromRow` uses the machinery of `FromJson` ([SEP-063](063-json.md)).
- Tests: values that look like SQL, with quotes and NUL; too few and too many values; all types
  there and back; two programs that write at once; a program that is killed during a transaction;
  damaged files; cancel; Python's `sqlite3` as the other side; ASan.

## Alternatives considered

- **SQLite inside of Sigil.** Always the same version, but 9 MB of C to compile, and each security
  fix would need a new Sigil.
- **A function for a transaction**, `db.transaction(run)`. The steps would have to be a function
  of their own.
- **Rows by position**, `row.get(0)`. It breaks when somebody adds a column.
- **Queries built from methods**, as an ORM does. That is a package.

## Decisions

| Question | Decision |
|---|---|
| `wal`: off, or on? | off: one file, and nothing to know. The guide says when to turn it on |
| `migrate` in this module? | yes: every program needs it, and it is small |
| The name `query_as`, as `json.parse_as`? | yes |

## Not included

- Functions in Sigil that SQL can call, copies of an open database, and full access to `PRAGMA`.
- Other databases. Their modules can have the same methods.

## Revision history

### Update — 2026-12-28

- Linked SQLite to standard errors, JSON and native dependency discovery.
