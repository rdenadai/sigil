# A server and one client on a keep-alive connection, in one process. It prints what one request allocates and how long
# it takes, and then the answer, which has to be the same in every build. The client's share is the same in every build.
#
# Arguments: the target of the request, how many headers the answer has, and how many requests are measured.

import std.formats.encoding as encoding
import std.network.http as http
import std.network.net as net
import std.system.env as env
import std.chrono.time as time
from std.network.http import HttpError, Request, Response

extern 'C' fn allocation_calls() -> int64

fn calls() -> int64:
    unsafe:
        return allocation_calls()

fn answer_headers(count: int64) -> map[string, string]:
    let headers: map[string, string] = {'date': 'Sun, 06 Nov 1994 08:49:37 GMT'}
    for i in 0..count:
        headers.set(`x-name-{i}`, `value number {i} of this header`)
    return headers

async fn main() -> Result[None, Error]:
    let target = env.args().get(0)
    let count = int64(env.args().get(1))
    let rounds = int64(env.args().get(2))
    async fn answer(request: Request) -> Result[Response, Error]:
        let text = `{request.path()} {request.url.query.get('page') ?? '-'}`
        return Ok(http.text(`{text};`, headers=answer_headers(count)))
    let listener = try await net.listen('127.0.0.1', 0)
    let serving = spawn(http.serve_on(answer, listener))
    let stream = try await net.connect('127.0.0.1', net.port(listener))
    let request = encoding.utf8(`GET {target} HTTP/1.1\r\nHost: localhost\r\n\r\n`)

    let first: list[byte] = []
    try await net.write(stream, request)
    loop first.len() == 0 or first.get(first.len() - 1) != b';':
        let piece = try await net.read(stream, 65536)
        assert piece is not None
        for letter in piece ?? []:
            first.append(letter)

    let before = calls()
    let started = time.monotonic()
    for _ in 0..rounds:
        try await net.write(stream, request)
        let left = first.len()
        loop left > 0:
            let piece = try await net.read(stream, 65536)
            assert piece is not None
            left -= (piece ?? []).len()
    let spent = time.monotonic().since(started).seconds()
    print(`{(calls() - before) // rounds} {int64(spent * 1000000000.0) // rounds}`)
    print(try encoding.from_utf8(first))
    try await net.close(stream)
    net.stop(listener)
    try await serving
    return Ok(None)
