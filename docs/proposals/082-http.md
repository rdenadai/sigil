---
sep: 082
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [networking, concurrency]
depends-on: [064, 068, 072, 076, 081]
related: [069, 070]
---

# HTTP

> **Status:** implemented. Answers #207. Uses [SEP-064](064-tcp-servers.md) (TCP),
> [SEP-072](072-tls.md) (TLS), [SEP-068](068-time-limits.md) (time limits),
> [SEP-081](081-urls.md) (URLs), and [SEP-076](076-gzip.md) (gzip).

**Guide:** [`std.network.http`](../lang/std/network/http.md). **Example:** [`21m-http.sl`](../examples/04-expert/21m-http.sl).

## Motivation

Most programs that talk to others do it over HTTP. This SEP gives the pieces: a client, and a
server that calls a function for each request. What a web framework adds, such as routes,
middleware, and login, stays outside. A framework needs nothing here that another package could
not use too.

## The client

```sigil
import std.network.http as http

async fn main() -> Result[None, Error]:
    let answer = try await http.get('https://example.com/users', query={'page': '2'})
    print(answer.status)                                       # 200
    print(answer.headers.get('content-type'))                  # application/json
    let users = try await answer.json_as[list[User]]()

    let made = try await http.post('https://example.com/users', json={'name': 'Ana'})
    if not made.ok():
        print(try await made.text())
    return Ok(None)
```

| Function | |
|---|---|
| `get(url)`, `post(url)`, `put(url)`, `patch(url)`, `delete(url)`, `head(url)` | one request |
| `request(method, url)` | the same, with any method |

They give a `Result[Response, HttpError]`, take a text or a `Url`, and have the options below. `get`,
`head`, and `delete` have none for a body, because servers may ignore it there. `request` takes a
body with every method.

| Option | Meaning |
|---|---|
| `query`, `headers` | a `map[string, string]`, or a `MultiMap` for repeated names |
| `json`, `form`, `text`, `body` | what to send: a `Json`, a map as a form sends it or a `FormData` with files, a text, or bytes. At most one of them |
| `timeout=time.seconds(30)` | for the whole answer, its body included |
| `redirects=10` | how many to follow. One more is an error, and with 0 the redirect is the answer |
| `trust` | as in `net.connect`, for a server with a certificate of your own. A `Client` has it for all its requests, because they share connections |

**A status such as 404 is an answer, not an error.** `answer.ok()` is true from 200 to 299. An
`HttpError` means that there was no answer: its `reason` is `BadUrl`, `Connection`, `Timeout`,
`TooLarge`, `TooManyRedirects`, or `BadMessage` for an answer that is not HTTP (`protocol` is a
reserved word). Two more are for what the program does: `InvalidArgument`, and `InvalidBody` for a
body that is not the JSON or the UTF-8 that was asked for.

For many requests to one place, make a `Client`. It keeps connections open, and holds what all
requests share:

```sigil
let api = http.Client(base='https://api.example.com/v1/', headers={'authorization': token})
let users = try await api.get('users')
```

Its `authorization` and cookies are for the server of `base` only. A page of results can have a
link to another server, and that one must not get them.

## The server

```sigil
import std.network.http as http
from std.network.http import Request, Response

async fn answer(request: Request) -> Result[Response, Error]:
    if request.path() == '/':
        return Ok(http.html('<h1>Hello</h1>'))
    if request.path() == '/users' and request.method == 'POST':
        let user = try await request.json_as[User]()
        return Ok(try http.json(user, status=201))
    return Ok(http.text('not found', status=404))

async fn main() -> Result[None, Error]:
    try await http.serve(answer, port=8080)
    return Ok(None)
```

`serve(handler, host='127.0.0.1', port=8080)` takes any function from a `Request` to a
`Result[Response, Error]`. A function that captures values and a method of an object are such
functions, so a framework gives its own.

**What becomes of an error.** The `Err` of a handler becomes the answer 500 with no detail, and
the message goes to the standard error output. There are two exceptions, which `request` makes
itself: a body that is too large gives 413, and one that is not the JSON that was asked for gives
400. The text of the 400 says what is wrong with the body, such as `name: the field is missing`, because
only the client can correct it.

| Options of `serve` | Default |
|---|---|
| `max_body` | 10 MB |
| `max_clients` | 10,000; the next ones wait |
| `read_timeout` | 30 seconds: for the headers to arrive, and then for each piece of the body |
| `write_timeout` | 30 seconds: for the client to take each piece of the answer |
| `idle_timeout` | 60 seconds, between two requests |
| `finish_within` | 30 seconds, for the last answers after a stop |
| `certificate`, `key`, `shared` | as in `net.listen` |

The server accepts with up to 16 Tasks, each for one of the `max_clients` places. With a single one,
a new client would wait for a round of all the requests that are ready, and at 500 busy connections
some waited for seconds.

The limits count pieces and not whole bodies, so a slow but steady upload is not cut. They do not
limit the handler, which can take as long as it needs. A client that never reads its answer loses
the connection, and does not hold one of the `max_clients` places for ever.

`serve` returns after SIGTERM or Ctrl+C ([SEP-069](069-stopping-a-service.md)), when the last
answers are out. After `finish_within` it cuts the connections that are left. This is a limit of
the server alone: it does not limit what the program does afterwards, such as saving its state.
To decide yourself when to stop, give a listener, `http.serve_on(handler, server)`, and stop it.

`serve` gives `Result[None, HttpError]`, with a plain record as its error, so a worker can return
it.

### More than one core

As with TCP: each worker listens for itself ([SEP-064](064-tcp-servers.md)). It also contains an
error of the program, such as an index out of range. The worker ends, the others go on, and a loop
as in [SEP-070](070-worker-pools.md) starts a new one:

```sigil
async fn start(port: int32) -> Result[None, HttpError]:
    return await http.serve(answer, port=port, shared=true)

# A worker that trapped gives an error, and a new one takes its place.
async fn keep(port: int32) -> Result[None, WorkerError]:
    loop:
        let failed = match await worker.join(try worker.spawn(start, port)):
            Ok(_) => false
            Err(_) => true
        if not failed:
            return Ok(None)
```

## The two messages

| `Request` | `Response` | |
|---|---|---|
| `method`, `url` | `status` | |
| `path()` | `ok()` | the path without the query, decoded |
| `client` | | the address of the client |
| `headers` | `headers` | |
| `cookies()` | `cookies()`, `set_cookie()`, `delete_cookie()` | |
| `text()`, `bytes()`, `json()`, `json_as[T]()`, `form()`, `form_data()` | the same | the whole body, with `await` |
| `read()` | `read()` | the next piece of the body, with `await`; `None` at the end |

- **Headers** are a `MultiMap` whose names ignore the case, and which keeps their order.
- **The body comes when you ask for it.** `text()` reads it up to the limit: `max_body` in the
  server, and 100 MB in the client, or `limit=`. `read()` has no limit, because the program never
  holds more than a piece. A body can be read once.
- What a handler has not read is read and thrown away if it is small. Otherwise the connection
  ends.

A server makes a `Response` with one of these. All take `status=` and `headers=`:

| Function | Body |
|---|---|
| `text(value)`, `html(value)`, `bytes(value)` | from memory, with the right `content-type` |
| `json(value)` | a `Result`, as `json.dump` |
| `file(path)` | `Result`: sends a file without loading it; the name decides the `content-type` |
| `stream(source)` | piece by piece: `source` is an `async fn() -> Result[Option[list[byte]], Error]`, called until it gives `None` |
| `redirect(url)` | none, status 303 |

If `source` fails, the status is already out. So the connection is cut, and the client sees that
something is missing.

A handler can also return the answer of a client. The headers that belong to one connection, such as
`transfer-encoding`, stay behind.

## Cookies and forms

```sigil
async fn answer(request: Request) -> Result[Response, Error]:
    if request.path() == '/login':
        let form = try await request.form()                    # MultiMap[string, string]
        let made = http.redirect('/')
        try made.set_cookie('session', start(form.get('name', '')), max_age=time.hours(12))
        return Ok(made)
    let sent = try await request.form_data(max_parts=20, max_part=1000000)
    let photo = sent.files.get('photo', Upload('', []))        # name, kind, and data
    return Ok(http.text(`{request.cookies().get('session', '?')} {photo.name}`))
```

- **`request.cookies()`** and `answer.cookies()` give a `map[string, string]`. Of a name that comes twice in a
  request, the first one wins, because browsers send the cookie with the longer path first.
- **`answer.set_cookie(name, value)`** has the options `path='/'`, `max_age`, `secure=true`,
  `http_only=true`, and `same_site=SameSite.Lax`. The defaults are the safe ones, and a server without `https`
  says `secure=false`. The enum has `Strict`, `Lax`, and `Everywhere`, which is the `None` of browsers: `None` is a
  reserved word, and the other name says what it does. Without `secure` it is an error, because browsers drop such
  a cookie without a word. `answer.delete_cookie(name)` sets it with an age of 0.
- A name that is no token, and a value or a path with a character that a cookie cannot have, is an error. It is not
  encoded, because the other side would have to know that.
- **`request.form()`** wants the type `application/x-www-form-urlencoded`, and **`request.form_data()`** wants
  `multipart/form-data`. Everything else is 400. More fields than `max_fields`, more parts than `max_parts`, a part
  above `max_part`, or a body above `limit` is 413.
- **`Upload.name` is never a path.** It is the last part behind `/` and `\`, and empty for `.` and `..`. The
  `kind` is the word of the client.
- **What two programs could read in two ways is refused**, as in the rules for the wire: text around the
  parts, a boundary behind a line end without `\r`, `filename*` next to `filename`, a parameter that comes twice, and
  a `content-transfer-encoding`. So a filter in front of the service sees the same files.
- The client sends a `FormData` with `form=`. Its boundary is random, so it cannot be in a file.
- **`request.status_of(error)`** is the status that the client will get for this error, so that a log does not
  show a 500 for a 400. The server uses the same function.

## Without async

`std.network.http_sync` has the same names and options for programs without `async`. Nothing has an
`await`:

```sigil
import std.network.http_sync as http

fn main() -> Result[None, Error]:
    let answer = try http.get('https://example.com')
    print(try answer.text())
    return Ok(None)
```

A call returns when the whole answer is in memory, so that no connection stays open between two calls.
Its `serve` takes an ordinary function, and answers one request after the other. The bodies arrive
before the turn of their request, so a slow client keeps nobody waiting. It is for a
script, a tool, or a test. The compiler rejects these calls in async code, as every call that
blocks.

## Rules for the wire

- HTTP/1.1, with connections that stay open and bodies in chunks, in both directions. The server
  also answers HTTP/1.0, and ends such a connection after the answer.
- The server takes a path or a whole URL of its own scheme as the address. `CONNECT` and `*`, which
  are for proxies and for the server as a whole, give 400.
- The status line has no words behind the number (`HTTP/1.1 200 `). Programs use the number, and HTTP/2
  has none.
- With `https`, `request.url` starts with `https`, so that a program can make links from it.
- A certificate that does not fit is an error with the reason `Connection` and the message of
  `net.connect`. An answer without a length has to end with the goodbye of TLS, because somebody
  could have cut it.
- **What could be read in two ways is refused:** two lengths, also when they are the same, a length and chunks, a space before
  the `:`, a line that ends without `\r`. Attacks on services behind a proxy live from such
  messages. The answer is 400, and the connection ends.
- A header with a line end in its name or value is `Err` when it is sent, so that nobody can add
  headers through a value.
- The first line and the headers have limits of 8 KB and 64 KB, and there are at most 200 headers.
- The client removes `authorization` and cookies when it follows a redirect to another host or port,
  and does not go from `https` to `http`. After 303 it uses GET, and for a POST also after 301 and
  302, as browsers do.
- A connection that waited can end just when the next request goes out. A request that may come
  twice (GET, HEAD, PUT, DELETE, OPTIONS) then goes out again.
- A body that a server does not read, and that is not short, ends the connection. The server reads on
  for up to two seconds first, because the system can drop an answer when unread bytes are left.
- A first line or headers that are too long give 431, and a request that is too slow 408.
- The client asks for gzip and unpacks it (#343), within the limit. It unpacks 4 KB at a time, so a
  body goes at most about 4 MB over the limit before it stops. The server does not pack by
  itself.

## Implementation notes

- In Sigil, over `std.network.net`, except for the search for the end of a line, which is C. One reader of
  messages for both sides. One class, `Connection`, knows the socket, and one function, `open`, makes
  connections, so TLS changes nothing else. Tests give it any bytes over a socket.
- `std.network.http` and `std.network.http_sync` only pass on the names of the files in `src/std/network/http/`, and a
  program gets those that it uses.
- **When OpenSSL is linked.** Every program with the client has it, also one that only asks for
  `http`: the URL can come from a file or from a redirect, so no compiler can know it. A server
  has it when the program has the word `certificate`. In all others, `certificate` and `key`
  without their names are an error of `serve`, and never a server in the open.
- A connection that waits in a `Client` can get messages of TLS, such as new keys. They are read
  before the next request, and are no reason to drop it.
- A file is read in the event loop, 64 KB at a time, as nginx does. A slow disk can hold the other
  clients for that long.
- `Response(status)` makes an answer without a body.
- In stages: messages and the server; the client and `Client`; `std.network.http_sync`; streams and files;
  gzip.
- `Request` can be made by hand, so that a framework can test its handlers without a network:
  `http.Request('GET', '/users')`.
- Tests: every message cut at every byte; the known attacks with lengths and chunks; slow clients;
  limits; cancelled and lost connections; `curl`, Python, and nginx as the other side; a load
  test; ASan.

## Alternatives considered

- **`Response` or `Result[Response, Error]`, both allowed for a handler.** One form is easier to
  pass around, and `try` is worth more than the two letters of `Ok`.
- **An object `Server` with `route`.** Routes are the first thing in which frameworks differ.
- **An error for each status from 400 on**, as some clients have it. Then the body, which says
  why, is lost or hidden in the error.
- **One `form()` for both kinds of forms.** A handler that expects a password would then also read files, and the
  `MultiMap` would need a type that is a text or a file.
- **Parts as a stream**, for files that do not fit in memory. A client of your own can send such a file as the
  body, which `read()` gives in pieces. It can be added next to `form_data`.
- **An option `cookies=` for the client.** A `cookie` header is one line, and each option is in 14 functions.
- **A field `status` in `HttpError`.** An error of an answer that the handler itself asked for is the same record, and
  must not become the 400 of this request.
- **Bodies in memory at once**, without `await`. A server would hold 10 MB for each client that
  sends slowly.
- **`get` and `async_get` in one module.** Each program uses one of them.

## Not included

- HTTP/2 and HTTP/3, WebSocket, proxies, and cookies that a client remembers. Each can be added
  without a change to what is here.
- Routes, middleware, sessions, templates, and login.

## Revision history

### Update — 2026-12-28

- Recorded TCP, deadlines, TLS, gzip and URL prerequisites. Linked shutdown and worker
  pools.
