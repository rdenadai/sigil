# The tables of the service, and what it asks them.
import std.files.digest as digest
import std.formats.encoding as encoding
import std.numbers.random as random
import std.data.sqlite as sqlite
from std.formats.json import FromJson, ToJson
from std.data.sqlite import AsyncDatabase, FromRow

@derive(FromRow, ToJson, FromJson)
export record Note:
    id: int64
    text: string

@derive(FromRow)
record Session:
    hash: list[byte]

const STEPS = [
    'CREATE TABLE sessions (id TEXT PRIMARY KEY, hash BLOB NOT NULL)',
    'CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL)',
]

export async fn open(path: string) -> Result[AsyncDatabase, Error]:
    let db = try await sqlite.connect(path, wal=true)
    try await db.migrate(STEPS)
    return Ok(db)

# The client gets `id.secret`. The table has only a digest, so a copy of it opens nothing.
export async fn open_session(db: AsyncDatabase) -> Result[string, Error]:
    let id = encoding.hex(try random.secure_bytes(8))
    let secret = encoding.hex(try random.secure_bytes(32))
    let _ = try await db.execute('INSERT INTO sessions VALUES (?, ?)', [id, digest.sha256(secret)])
    return Ok(`{id}.{secret}`)

export async fn is_open(db: AsyncDatabase, session: string) -> Result[bool, Error]:
    let words = session.split('.')
    if words.len() != 2:
        return Ok(false)
    let found = try await db.query_as[Session]('SELECT hash FROM sessions WHERE id = ?', [words.get(0)])
    return Ok(found.len() == 1 and digest.same(found.get(0).hash, digest.sha256(words.get(1))))

# RETURNING gives the id. `last_id()` after an `await` can be that of another request.
export async fn add_note(db: AsyncDatabase, text: string) -> Result[Note, Error]:
    return Ok((try await db.query_as[Note]('INSERT INTO notes (text) VALUES (?) RETURNING id, text', [text])).get(0))

export async fn notes(db: AsyncDatabase, limit: int64) -> Result[list[Note], Error]:
    return Ok(try await db.query_as[Note]('SELECT id, text FROM notes LIMIT ?', [limit]))

export async fn note(db: AsyncDatabase, id: string) -> Result[Option[Note], Error]:
    let found = try await db.query_as[Note]('SELECT id, text FROM notes WHERE id = ?', [id])
    return Ok(found.len() == 0 ? None : found.get(0))
