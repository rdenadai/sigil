# `std.network.http`: HTTP

**Status: implemented.**

`std.network.http` is a client, and a server that calls a function for each request. `std.network.http_sync` has
the same without `async`.

```sigil
import std.network.http as http

async fn main() -> Result[None, Error]:
    let answer = try await http.get('https://example.com/users', query={'page': '2'})
    print(answer.status)                                # 200
    print(answer.headers.get('Content-Type'))           # application/json
    print(try await answer.json())
    return Ok(None)
```

Run [`21m-http.sl`](../../../examples/04-expert/21m-http.sl) for a server and its client in one
program. [`34-web-service/`](../../../examples/04-expert/34-web-service/main.sl) is a small service with
a router, a login, SQLite, a log, and workers.

## The client

| Function | Sends |
|---|---|
| `get(url)`, `head(url)`, `delete(url)` | a request without a body |
| `post(url)`, `put(url)`, `patch(url)` | a request that can have one |
| `request(method, url)` | any method, with or without a body |

Each is `async` and gives a `Result[Response, HttpError]`. The `url` is a `string` or a
[`Url`](../formats/url.md). A user and a password in it are sent as `Basic`. The options:

| Option | Default | Meaning |
|---|---|---|
| `query` | `{}` | a `map[string, string]`, or a `MultiMap` for repeated names. It goes behind the query of the URL |
| `headers` | `{}` | the same two types. The module names them together `Fields` |
| `json` | | any value that [`Json`](../formats/json.md) takes. For a `null` alone, use `text` |
| `form` | | a map, as a form in a page sends it, or a [`FormData`](#files) with files |
| `text`, `body` | | a `string`, or a `list[byte]` |
| `timeout` | 30 seconds | for the whole answer, its body included |
| `redirects` | 10 | how many to follow. With 0, the redirect itself is the answer |
| `trust` | | a file with the certificates to trust in place of those of the system, for a server of your own |

A request has one of `json`, `form`, `text`, and `body`, and each sets its `content-type`.

**A status such as 404 is an answer, not an error.** `ok()` is true from 200 to 299.

### Many requests: `Client`

A `Client` keeps its connections open, and has what all requests share:

```sigil
let api = http.Client(base='https://api.example.com/v1/', headers={'authorization': 'Bearer 1234'})
let users = try await api.get('users')
let page = try await api.get('users', query={'page': '2'})
```

It has the functions above as methods. `trust` belongs to the `Client`, and not to a request. A URL is relative to `base`, as a link on that page: `users`
stays in `/v1/`, and `/users` does not.

### What leaves the program

- `authorization`, `cookie`, `proxy-authorization`, and a `host` of your own stay with their server. A redirect to another
  host or port loses them, and so do the shared headers of a `Client` for a URL of another server.
- `https` checks the server, and nothing turns that off. A redirect from `https` to `http` is an error.
- After status 303, and for a POST also after 301 and 302, the next request is a GET without a body.
- A server can close a connection that waits, just when the next request goes out. GET, HEAD, PUT,
  DELETE, and OPTIONS then go out once more, and a POST is an error.
- The client asks for gzip and unpacks it. With an `accept-encoding` of your own, you get the bytes
  as they come.

## The server

```sigil
import std.network.http as http
from std.network.http import Request, Response
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record User:
    name: string

async fn answer(request: Request) -> Result[Response, Error]:
    if request.path() == '/users' and request.method == 'POST':
        let user = try await request.json_as[User]()
        return Ok(try http.json(user, status=201))
    return Ok(http.text('not found', status=404))

async fn main() -> Result[None, Error]:
    try await http.serve(answer, port=8080)
    print('all answers are out')
    return Ok(None)
```

`serve` takes any function from a `Request` to a `Result[Response, Error]`, also a method of an object:
`http.serve(app.answer)`.

An `Err` becomes the answer 500 without a detail, and its message goes to stderr. The errors of a
body are not yours to handle: give them back with `try`, and the answer is 400 for a text that is not
the JSON or the form you asked for, with what is wrong as its text. It is 413 for a body that is too long, and
408 for one that stopped coming.

| Option | Default | |
|---|---|---|
| `host` | `'127.0.0.1'` | this machine only. `'0.0.0.0'` or `'::'` is for every network |
| `port` | `8080` | |
| `shared` | `false` | several servers for one port, as in [`net.listen`](net.md) |
| `certificate`, `key` | | two files, for `https` |
| `max_body` | 10 MB | what `text()`, `bytes()`, and `json()` read |
| `max_clients` | 10,000 | the next ones wait |
| `read_timeout` | 30 seconds | for all headers, and then for each piece of the body |
| `write_timeout` | 30 seconds | for the client to take each piece of the answer |
| `idle_timeout` | 60 seconds | between two requests |
| `finish_within` | 30 seconds | for the last answers after a stop |

Nothing limits the handler. Use [`time.timeout`](../chrono/time.md#time-limits-timeout) in it.

`serve` ends after SIGTERM or Ctrl+C: it takes no more clients, finishes the answers it owes, and
cuts what is left after `finish_within`. `serve_on(handler, listener)` takes a listener of
[`net.listen`](net.md) and the options from `max_body` on. It ends when you stop the listener.

An error of the program, such as an index out of range, ends the program. With
[workers](../../04-expert/16-workers.md), it ends one of them, and a loop starts the next:

```sigil
async fn start(port: int32) -> Result[None, HttpError]:
    return await http.serve(answer, port=port, shared=true)

async fn keep(port: int32) -> Result[None, WorkerError]:
    loop:
        let failed = match await worker.join(try worker.spawn(start, port)):
            Ok(_) => false
            Err(_) => true
        if not failed:
            return Ok(None)
```

### `https`

```sigil
try await http.serve(answer, host='0.0.0.0', port=443, certificate='cert.pem', key='key.pem')
```

`request.url` then starts with `https`. The rules of [TLS](net.md#tls) hold: the files are read once,
and a wrong one is an error of `serve`. Name the two arguments, as here: by their place alone they are
an error. For `serve_on`, give them to `net.listen`.

A server on port 80 that only sends people to the other one:

```sigil
async fn move(request: Request) -> Result[Response, Error]:
    return Ok(http.redirect(`https://example.com{request.path()}`, status=308))
```

### Making a `Response`

| Function | Body |
|---|---|
| `text(value)`, `html(value)` | a `string` |
| `bytes(value)` | a `list[byte]` |
| `json(value)` | a `Result`: any value with [`ToJson`](../formats/json.md) |
| `file(path)` | a `Result`: a file, piece by piece. The name decides the `content-type` |
| `stream(source)` | piece by piece: `source` is an `async fn() -> Result[Option[list[byte]], Error]`, called until it gives `None` |
| `redirect(url)` | none, with status 303 |

All take `status=` and `headers=`. `Response(204)` has no body. The answer of a client is a
`Response`, too, so a handler can pass it on.

- When `source` fails, the status is already out. The connection is cut, so that the client sees that
  something is missing.
- `file` takes the path as it is. Check a path that comes from a request: `..` can be in it.

### Cookies

`request.cookies()` is a `map[string, string]` of what the browser sent. An answer sets and deletes them:

```sigil
async fn answer(request: Request) -> Result[Response, Error]:
    if request.path() == '/logout':
        let bye = http.redirect('/')
        try bye.delete_cookie('session')
        return Ok(bye)
    let made = http.text(`hello {request.cookies().get('name', 'stranger')}`)
    try made.set_cookie('session', '6f1c', max_age=time.hours(12))
    return Ok(made)
```

| Option of `set_cookie` | Default | |
|---|---|---|
| `path` | `'/'` | the browser sends it for this path and all below |
| `max_age` | | a [`Duration`](../chrono/time.md). Without it, the cookie ends with the browser |
| `secure` | `true` | only over `https`. On `http://localhost`, most browsers take it, too. Other addresses without `https` need `secure=false` |
| `http_only` | `true` | JavaScript in the page cannot read it |
| `same_site` | `SameSite.Lax` | what another site can cause: `Lax` sends it when the user follows a link, `Strict` never, and `Everywhere` always, which needs `secure` |

- A value has printable ASCII without spaces, `"`, `,`, `;`, and `\`. Everything else is an `Err`, so that nobody
  adds an option through a value. For other texts, use [`url.encode`](../formats/url.md) and `url.decode`.
- A cookie comes from the client, who can change it. Send a random name of a session, not `admin=yes`.
- `delete_cookie(name)` needs the `path` and the `secure` that the cookie was set with.
- For the client, `answer.cookies()` has what the answer sets. It is not kept: send it with
  `` headers={'cookie': `session={value}`} ``.

### Forms

```sigil
async fn order(request: Request) -> Result[Response, Error]:
    let form = try await request.form()
    return match int64.parse(form.get('count', '')):
        Ok(count) => Ok(http.text(`{count} of {form.get_all('kind')}`))
        Err(_) => Ok(http.text('count: expected a number', status=400))
```

`form()` gives a [`MultiMap`](../data/collections.md#multimap): a page can send a name several times.

> **Do not write `int64(text)` for a text from a request.** A text that is no number ends the program, or the
> worker, for all clients. `int64.parse` gives a `Result`. The same holds for `list.get(at)` with a number from
> outside.

A body that is not a form gives 400, and more than `max_fields=1000` of them 413. Return the error with `try`.

### Files

A page sends files with `<form method="post" enctype="multipart/form-data">`:

```sigil
async fn upload(request: Request) -> Result[Response, Error]:
    let form = try await request.form_data(limit=5000000, max_parts=20, max_part=1000000)
    for file in form.files.get_all('photo'):
        print(`{file.name} {file.kind} {file.data.len()}`)       # cat.png image/png 48213
    return Ok(http.text(form.fields.get('title', '')))
```

It gives a `FormData`: `fields` is a `MultiMap[string, string]`, and `files` a `MultiMap[string, Upload]`.

| Option | Default | More than that is 413 |
|---|---|---|
| `limit` | `max_body` | the whole body |
| `max_parts` | 1000 | fields and files |
| `max_part` | the whole body | the bytes of each |

- **`name` is only the last part of what the client sent**, without folders, and empty for `..`. It is still a
  text of the client: two of them can send the same one, or `.htaccess`. Save a file under a name of your own, such as a
  [`uuid`](../formats/uuid.md), and keep `name` to show it.
- `kind` is what the client says. An `.html` or `.svg` that you send back runs in your site.
- All of it is in memory. For a large file, let the client send it as the body, and use `read()`.
- A field of a page without a chosen file is not in `files`.

A client sends the same with `form=`:

```sigil
let form = FormData(fields={'title': 'Cat'}, files={'photo': Upload('cat.png', data)})
let answer = try await http.post(url, form=form)
```

`kind=` is a third argument of `Upload`. Without it, the name decides.

### The status in your log

A handler that gives an error back does not see the answer. `request.status_of(error)` is the status that the client
gets: 400, 408, or 413 for what is wrong with the body of this request, and otherwise 500.

```sigil
async fn logged(request: Request) -> Result[Response, Error]:
    let answer = await handler(request)
    let status = match answer:
        Ok(found) => found.status
        Err(error) => request.status_of(error)
    log.info('request', {'path': request.path(), 'status': status})
    return answer
```

### Adapting an external framework

An adapter can dispatch a `Request` to a route and return that route's
`Result[Response, Error]`. The
[async example](../../../examples/04-expert/21o-http-async-adapter.sl) passes an
async handler to `std.network.http.serve`. The
[sync example](../../../examples/04-expert/21p-http-sync-adapter.sl) uses an
ordinary function with `std.network.http_sync.serve`. Both use the public HTTP
modules.

- Use `request.method` and the decoded `request.path()` to compare an exact
  route. `request.url.path` keeps the percent escapes. A router that matches
  separate segments can use `request.url.parts()`, so an encoded slash stays
  inside its segment.
- Read query values from `request.url.query` and headers from `request.headers`.
  `get(name)` reads the first value. `get_all(name)` keeps repeated values.
  Header names are case-insensitive. A framework can pass a `Headers` value
  to a response to send repeated fields.
- Read the body once. Let `try` propagate errors from `request.json_as[T]()`
  to the server, which knows the appropriate HTTP status for failures recorded
  on that request. Use `request.status_of(error)` when logging one. Use
  `try http.json(value)` when constructing a JSON response, because
  serialization returns a `Result`.
- Choose application statuses in the adapter. The examples return 404 for an
  unknown route, 405 with `Allow` for a known route with another method, and
  422 when a successfully decoded note is empty.

Run either example without arguments to exercise its handler using requests
created in memory. Pass a port to run the same adapter as a server.

```sh
sigil run docs/examples/04-expert/21o-http-async-adapter.sl -- 8080
sigil run docs/examples/04-expert/21p-http-sync-adapter.sl -- 8081
```

## `Request` and `Response`

| `Request` | `Response` | |
|---|---|---|
| `method`, `url` | `status`, `url` | the `url` of an answer is the last one after redirects |
| `client` | | the [`Address`](net.md) of the client. Behind a proxy, it is that of the proxy |
| `path()` | `ok()` | the path without the query, decoded |
| `headers` | `headers` | |
| `length` | `length` | the bytes of the body, or -1 when nobody knows them yet |

Both have these for the body:

```text
async fn text(limit: Option[int64] = None) -> Result[string, HttpError]
async fn bytes(limit: Option[int64] = None) -> Result[list[byte], HttpError]
async fn json(limit: Option[int64] = None) -> Result[Json, HttpError]
async fn json_as[T: FromJson](limit: Option[int64] = None) -> Result[T, HttpError]
async fn form(limit: Option[int64] = None, max_fields: int64 = 1000) -> Result[MultiMap[string, string], HttpError]
async fn form_data(limit: Option[int64] = None, max_parts: int64 = 1000, max_part: Option[int64] = None) -> Result[FormData, HttpError]
async fn read() -> Result[Option[list[byte]], HttpError]
async fn load() -> Result[None, HttpError]
```

- The body comes when you ask for it, and **can be read once**.
- `read` gives the next piece, and `None` at the end. It has no limit. The others read all of it, up to
  `max_body` in a server, 100 MB in a client, or `limit`.
- `load` brings the body into memory, for example before the connection has to end.
- `text` wants UTF-8. For another encoding, take the `bytes`.

`Headers` is a [`MultiMap[string, string]`](../data/collections.md#multimap) whose names ignore the case.

`Request('GET', '/users?page=2', headers={}, body='')` makes a request by hand, so a test can call a
handler without a network.

## Without async: `std.network.http_sync`

```sigil
import std.network.http_sync as http

fn main() -> Result[None, Error]:
    let answer = try http.get('https://example.com')
    print(try answer.text())
    return Ok(None)
```

It has the same names and options, and nothing has an `await`. These are the differences:

- A call returns when the whole answer is in memory, at most 100 MB. A `Client` shares its headers, but
  opens a connection for each request.
- `serve` takes an ordinary function, calls it for one request after the other, and has no
  `serve_on`. A handler that asks its own server gets no answer. It reads the bodies of all clients
  before their turn, so they can take `max_clients` times `max_body` of memory. Lower one of them.
- The `source` of `stream` is an ordinary function.
- Async code cannot call it: that would stop every Task.

## What it refuses

A message that two programs could read in two ways is the way into a service behind a proxy. Both
sides refuse it: two lengths, also when they are the same, a length and chunks, a header that goes on
in the next line, a space before the `:`, a line that ends without CR, a control character in a
header, and a length behind a blank other than a space or a tab. The server also refuses an address
with a `#`, a user, or bytes that are not UTF-8. It answers 400 and ends the connection. Its first
line can have 8 KB (or it answers 431), and the headers 64 KB and 200 lines.

A form with files is read as strictly, and gives 400: bytes in front of the first boundary or after the last one, a
boundary behind a line end without CR, a part without a name or with `filename*`, a name that comes twice in
one header, and a `content-transfer-encoding` such as `base64`.

A header that you send with a line end in it is an error, so nobody adds a header through a value.

It speaks HTTP/1.1, and the server also HTTP/1.0, whose connections end after one answer. The server
takes no `CONNECT` and no `*` as an address, and its status line has no words behind the number. A path in the form `//name` or a query with raw
`[` works, as browsers send them. There are no cookies that a client remembers, no proxies, and no
WebSocket.

## `HttpError`

A record with a `message: string` and a `reason` of the enum `HttpReason`:

| Reason | Meaning |
|---|---|
| `BadUrl` | the text is no URL, or not one of HTTP |
| `InvalidArgument` | two bodies, a wrong method, header, or cookie, or a body that was read before |
| `Connection` | there is no connection, it ended too early, or the certificate is wrong. The message says which |
| `Timeout` | the time is over |
| `TooLarge` | the headers or the body |
| `TooManyRedirects` | |
| `BadMessage` | the other side does not follow HTTP |
| `InvalidBody` | the body is not UTF-8, or not the JSON or the form that was asked for, or the `source` of a stream failed |

[Standard library](../README.md)

Designed in: [SEP-082: HTTP](../../../proposals/082-http.md).
