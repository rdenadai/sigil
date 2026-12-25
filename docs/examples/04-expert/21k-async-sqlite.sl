# A database in async code: other Tasks run while a call waits for the disk.

import std.data.sqlite as sqlite
import std.chrono.time as time
from std.data.sqlite import FromRow, SqliteError

@derive(FromRow)
record Note:
    id: int64
    text: string

async fn save(db: sqlite.AsyncDatabase, text: string) -> Result[int64, SqliteError]:
    let work = try await db.begin()
    try await work.execute('INSERT INTO notes (text) VALUES (?)', [text])
    try await work.commit()
    return Ok(db.last_id())

async fn main() -> Result[None, Error]:
    let db = try await sqlite.connect(':memory:')
    try await db.migrate(['CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT)'])
    print(try await save(db, 'water the plants'))
    print(try await save(db, 'read a book'))
    print(try await db.query_as[Note]('SELECT * FROM notes WHERE id = :id', {'id': 2}))

    let rows = try await db.rows('SELECT text FROM notes ORDER BY id')
    loop true:
        let row = try await rows.next()
        if row is None:
            break
        print(row)

    # This query has no end, and a cancelled call stops.
    let endless = spawn(db.query('WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT max(x) FROM n'))
    await time.sleep(time.milliseconds(10))
    cancel(endless)
    print(try await db.query('SELECT count(*) AS notes FROM notes'))
    try await db.close()
    return Ok(None)
