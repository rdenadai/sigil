# The server of the keep-alive workload: `server http FILE`, `server routing FILE` or `server json FILE`. It listens on a
# free port of 127.0.0.1, writes the port and a new line to FILE, and answers until SIGTERM. `measure.py` puts
# `router.sl` of the web service example next to it, and load.py has the requests and the answers that they must get.

import std.files.io as io
import std.network.http as http
import std.network.net as net
import std.system.env as env
import std.system.log as log
import std.system.process as process
from std.formats.json import FromJson, ToJson
from std.network.http import Request, Response
from router import Router

@derive(FromJson, ToJson)
record User:
    id: int64
    name: string
    admin: bool

fn user(id: int64) -> User:
    return User { id: id, name: `Ana "{id}" é\n`, admin: id % 2 == 0 }

fn sixteen_kib() -> string:
    let pieces: list[string] = []
    for _ in 0..1024:
        pieces.append('0123456789abcdef')
    return ''.join(pieces)

# Made once, so that the request for it measures the server and not the making of a text.
let LARGE = sixteen_kib()

async fn plain(request: Request) -> Result[Response, Error]:
    if request.path() == '/plain':
        return Ok(http.text('Hello, world!\n'))
    if request.path() == '/large':
        return Ok(http.text(LARGE))
    if request.path() == '/echo' and request.method == 'POST':
        return Ok(http.bytes(try await request.bytes()))
    return Ok(http.text('not found', status=404))

async fn documents(request: Request) -> Result[Response, Error]:
    if request.path() == '/users/1':
        return Ok(try http.json(user(1)))
    if request.path() == '/users' and request.method == 'POST':
        let given = try await request.json_as[User]()
        return Ok(try http.json(given, status=201))
    if request.path() == '/users':
        let users: list[User] = []
        for id in 0..50:
            users.append(user(id))
        return Ok(try http.json(users))
    return Ok(http.text('not found', status=404))

async fn health(request: Request, parts: map[string, string]) -> Result[Response, Error]:
    return Ok(http.text('ok'))

async fn one_user(request: Request, parts: map[string, string]) -> Result[Response, Error]:
    return Ok(http.text(`user {parts.get('id', '')}`))

async fn one_post(request: Request, parts: map[string, string]) -> Result[Response, Error]:
    return Ok(http.text(`user {parts.get('id', '')} post {parts.get('post', '')}`))

async fn main() -> Result[None, Error]:
    # The router writes a line for each request. It is not a part of the work that is measured.
    log.setup(level=log.Level.Error)
    let mode = env.args().get(0)
    let router = Router()
    router.on('GET /health', health)
    router.on('GET /users/:id', one_user)
    router.on('GET /users/:id/posts/:post', one_post)
    let listener = try await net.listen('127.0.0.1', 0)
    let serving = mode == 'routing' ? spawn(http.serve_on(router.answer, listener)) : mode == 'json' ? spawn(http.serve_on(documents, listener)) : spawn(http.serve_on(plain, listener))
    # Not `print`: a pipe keeps it in a buffer until the program ends.
    try await io.write_text(env.args().get(1), `{net.port(listener)}\n`)
    let _ = await process.wait_for_stop()
    net.stop(listener)
    try await serving
    return Ok(None)
