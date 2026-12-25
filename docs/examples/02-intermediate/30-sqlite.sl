# Keep data in SQLite: tables, records, transactions, and the same calls in async code.

import std.data.sqlite as sqlite
from std.data.sqlite import FromRow, SqliteError

@derive(FromRow)
record Account:
    id: int64
    owner: string
    cents: int64
    note: Option[string]

const STEPS: list[string] = [
    'CREATE TABLE accounts (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, cents INTEGER CHECK (cents >= 0))',
    'ALTER TABLE accounts ADD COLUMN note TEXT',
]

# After an error `work` goes away without a commit, so nothing of it stays.
fn move(db: sqlite.Database, cents: int64, source: int64, target: int64) -> Result[None, SqliteError]:
    let work = try db.begin()
    try work.execute('UPDATE accounts SET cents = cents + ? WHERE id = ?', [cents, target])
    try work.execute('UPDATE accounts SET cents = cents - ? WHERE id = ?', [cents, source])
    return work.commit()

fn show(db: sqlite.Database) -> Result[None, SqliteError]:
    for account in try db.query_as[Account]('SELECT * FROM accounts ORDER BY id'):
        print(account)
    return Ok(None)

fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    try db.migrate(STEPS)
    print(try db.execute('INSERT INTO accounts (owner, cents) VALUES (?, ?), (?, ?)', ['Ana', 1000, 'Bia', 0]))

    # A value is never a part of the SQL, whatever it says.
    let strange = '\'); DROP TABLE accounts; --'
    try db.execute('UPDATE accounts SET note = :note WHERE owner = :owner', {'note': strange, 'owner': 'Bia'})

    try move(db, 300, 1, 2)
    try show(db)
    match move(db, 5000, 1, 2):
        Ok(_) => print('moved')
        Err(error) => print(`{error.reason}: {error.message}`)
    try show(db)

    # A row is a map, and `rows` has only one of them in memory.
    for row in try db.rows('SELECT owner, cents / 100.0 AS total FROM accounts'):
        print(row)
    try db.close()
    match db.query('SELECT 1'):
        Ok(_) => print('open')
        Err(error) => print(`{error.reason}: {error.message}`)
    return Ok(None)
