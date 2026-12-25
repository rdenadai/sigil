# What the service answers.
import std.digest as digest
import std.encoding as encoding
import std.http as http
import std.url as urls
import std.worker as worker
import store as store
from router import Router
from std.http import Request, Response
from std.json import FromJson
from std.sqlite import AsyncDatabase

@derive(FromJson)
record NewNote:
    text: string

record Attempt:
    given: string
    hash: string

fn is_right(attempt: Attempt) -> bool:
    return digest.check_password(attempt.given, attempt.hash)

fn cookie(request: Request, name: string) -> string:
    for pair in request.headers.get('cookie', '').split(';'):
        let words = pair.trim().split('=')
        if words.len() == 2 and words.get(0) == name:
            return words.get(1)
    return ''

class Pages:
    db: AsyncDatabase
    hash: string

    fn new(db: AsyncDatabase, hash: string):
        self.db = db
        self.hash = hash

    # Only somebody with a session reaches the handler.
    pub fn private(self, handler: Callable[Request, map[string, string], Task[Result[Response, Error]]]) -> Callable[Request, map[string, string], Task[Result[Response, Error]]]:
        async fn checked(request: Request, parts: map[string, string]) -> Result[Response, Error]:
            if try await store.is_open(self.db, cookie(request, 'session')):
                return await handler(request, parts)
            return Ok(http.text('log in first', status=401))
        return checked

    # The check is slow on purpose, so another thread does it.
    pub async fn login(self, request: Request, _: map[string, string]) -> Result[Response, Error]:
        let form = try urls.parse_query(try await request.text())
        let checking = try worker.spawn(is_right, Attempt { given: form.get('password', ''), hash: self.hash })
        if not try await worker.join(checking):
            return Ok(http.text('wrong password', status=403))
        let value = `session={try await store.open_session(self.db)}; HttpOnly; SameSite=Lax; Path=/`
        return Ok(http.redirect('/notes', headers={'set-cookie': value}))

    # The `try` of a wrong body answers 400, and says what is wrong with it.
    pub async fn add(self, request: Request, _: map[string, string]) -> Result[Response, Error]:
        let given = try await request.json_as[NewNote]()
        return Ok(try http.json(try await store.add_note(self.db, given.text), status=201))

    pub async fn all(self, request: Request, _: map[string, string]) -> Result[Response, Error]:
        return match int64.parse(request.url.query.get('limit', '100')):
            Ok(limit) => Ok(try http.json(try await store.notes(self.db, limit)))
            Err(error) => Ok(http.text(`limit: {error}`, status=400))

    pub async fn one(self, _: Request, parts: map[string, string]) -> Result[Response, Error]:
        let note = try await store.note(self.db, parts.get('id', ''))
        return Ok(note is None ? http.text('no such note', status=404) : try http.json(note))

    # One note after the other, as a text to save
    pub async fn save(self, _: Request, parts: map[string, string]) -> Result[Response, Error]:
        let left = try await store.notes(self.db, 1000)
        async fn next() -> Result[Option[list[byte]], Error]:
            return Ok(left.len() == 0 ? None : encoding.utf8(`{left.remove(0).text}\n`))
        return Ok(http.stream(next, headers={'content-type': 'text/plain; charset=utf-8'}))

# The path is that from the root of the repository, where the examples run.
async fn about(_: Request, parts: map[string, string]) -> Result[Response, Error]:
    return Ok(try http.file('docs/examples/04-expert/34-web-service/sigil.toml'))

export fn routes(db: AsyncDatabase, hash: string) -> Router:
    let pages = Pages(db, hash)
    let router = Router()
    router.on('POST /login', pages.login)
    router.on('POST /notes', pages.private(pages.add))
    router.on('GET /notes', pages.private(pages.all))
    router.on('GET /notes/:id', pages.private(pages.one))
    router.on('GET /save', pages.private(pages.save))
    router.on('GET /about', about)
    return router
