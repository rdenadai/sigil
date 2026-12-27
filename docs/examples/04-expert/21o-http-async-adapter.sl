# A minimal router written against the public HTTP interface.
import std.network.http as http
import std.system.env as env
from std.network.http import Headers, Request, Response
from std.formats.json import FromJson, ToJson

@derive(FromJson)
record Note:
    text: string

record UsageError:
    message: string

@derive(ToJson)
record Receipt:
    text: string
    raw_path: string
    labels: list[string]
    tags: list[string]

async fn answer(request: Request) -> Result[Response, Error]:
    if request.path() != '/notes':
        return Ok(http.text('not found', status=404))
    if request.method != 'POST':
        return Ok(http.text('method not allowed', status=405, headers={'Allow': 'POST'}))

    # Return request body errors to the server so it can choose the HTTP status.
    let note = try await request.json_as[Note]()
    if note.text == '':
        return Ok(http.text('empty note', status=422))

    let receipt = Receipt {
        text: note.text,
        raw_path: request.url.path,
        labels: request.url.query.get_all('label'),
        tags: request.headers.get_all('X-Tag'),
    }
    return Ok(try http.json(receipt, status=201))

async fn main() -> Result[None, Error]:
    let args = env.args()
    if args.len() != 0:
        let port = match int32.parse(args.get(0)):
            Ok(number) => number
            Err(_) => 0
        if port < 1 or port > 65535:
            return Err(UsageError { message: 'use a port from 1 to 65535' })
        try await http.serve(answer, port=port)
        return Ok(None)

    # With no arguments, exercise the same adapter without opening a socket.
    let headers = Headers()
    headers.add('Content-Type', 'application/json')
    headers.add('X-Tag', 'first')
    headers.add('x-tag', 'second')
    let accepted = try await answer(Request('POST', '/n%6Ftes?label=a&label=b', headers, '{"text":"draft"}'))
    print(`{accepted.status} {try await accepted.text()}`)

    for request in [Request('GET', '/missing'), Request('GET', '/notes'),
                    Request('POST', '/notes', headers, '{"text":""}'),
                    Request('POST', '/notes', headers, '{"text":1}')]:
        let status = match await answer(request):
            Ok(response) => response.status
            Err(error) => request.status_of(error)
        print(status)
    return Ok(None)
