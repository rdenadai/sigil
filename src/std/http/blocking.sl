module std.http.blocking

import std.http as http
import std.time as time
from std.collections import MultiMap
from std.http import FormData, Headers, HttpError, HttpReason, SameSite
from std.http.cookies import cookie_line, new_cookies, sent_cookies
from std.io import IoError
from std.json import FromJson, Json, JsonError, ToJson
from std.net import Address
from std.time import Duration
from std.url import Url

# std.http_sync: the names and options of std.http, and calls that wait.

# Runs the work to its end, also inside a handler of serve, which runs in a Task.
fn finished[T](work: Task[Result[T, HttpError]]) -> Result[T, HttpError]:
    let found: list[Result[T, HttpError]] = []
    async fn store() -> None:
        found.append(await work)
    run(store())
    if found.len() == 0:
        return Err(HttpError { reason: HttpReason.Connection, message: 'the server stopped' })
    return found.get(0)

# What a request and a response share. The whole body is in memory.
export class Message:
    pub headers: Headers = Headers()
    pub whole: http.Message

    fn new(whole: http.Message):
        self.whole = whole
        self.headers := whole.headers

    pub fn read(self) -> Result[Option[list[byte]], HttpError]:
        return finished(self.whole.read())

    pub fn bytes(self, limit: Option[int64] = None) -> Result[list[byte], HttpError]:
        return finished(self.whole.bytes(limit))

    pub fn text(self, limit: Option[int64] = None) -> Result[string, HttpError]:
        return finished(self.whole.text(limit))

    pub fn json(self, limit: Option[int64] = None) -> Result[Json, HttpError]:
        return finished(self.whole.json(limit))

    pub fn json_as[T: FromJson](self, limit: Option[int64] = None) -> Result[T, HttpError]:
        return finished(self.whole.json_as[T](limit))

    pub fn form(self, limit: Option[int64] = None, max_fields: int64 = 1000) -> Result[MultiMap[string, string], HttpError]:
        return finished(self.whole.form(limit, max_fields))

    pub fn form_data(self, limit: Option[int64] = None, max_parts: int64 = 1000, max_part: Option[int64] = None) -> Result[FormData, HttpError]:
        return finished(self.whole.form_data(limit, max_parts, max_part))

    pub fn status_of(self, error: Error) -> int32:
        return self.whole.status_of(error)

export class Request(Message):
    pub method: string
    pub url: Url = Url()
    pub client: Address

    fn new(method: string, address: Union[string, Url], headers: Union[MultiMap[string, string], map[string, string]] = {}, body: Union[string, list[byte]] = '', client: Address = Address { host: '127.0.0.1', port: 0 }, whole: Option[http.Request] = None):
        super(whole ?? http.Request(method, address, headers, body, client))
        self.method = method
        self.url := http.Request(method, address).url
        self.client = client

    pub fn path(self) -> string:
        return http.Request(self.method, self.url).path()

    pub fn cookies(self) -> map[string, string]:
        return sent_cookies(self.headers)

export class Response(Message):
    pub status: int32
    # Where the answer came from, after all redirects
    pub url: Url

    fn new(status: int32, headers: Union[MultiMap[string, string], map[string, string]] = {}, body: list[byte] = [], whole: Option[http.Response] = None, url: Url = Url()):
        super(whole ?? http.Response(status, headers, body))
        self.status = status
        self.url = url

    pub fn ok(self) -> bool:
        return self.status >= 200 and self.status < 300

    pub fn set_cookie(self, name: string, value: string, path: string = '/', max_age: Option[Duration] = None, secure: bool = true, http_only: bool = true, same_site: SameSite = SameSite.Lax) -> Result[None, HttpError]:
        self.headers.add('set-cookie', try cookie_line(name, value, path, max_age, secure, http_only, same_site))
        return Ok(None)

    pub fn delete_cookie(self, name: string, path: string = '/', secure: bool = true) -> Result[None, HttpError]:
        return self.set_cookie(name, '', path, time.seconds(0), secure)

    pub fn cookies(self) -> map[string, string]:
        return new_cookies(self.headers)

fn made(answer: http.Response) -> Response:
    return Response(answer.status, whole=answer, url=answer.url)

export fn text(value: string, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return made(http.text(value, status, headers))

export fn html(value: string, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return made(http.html(value, status, headers))

export fn bytes(value: list[byte], status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return made(http.bytes(value, status, headers))

export fn json[T: ToJson](value: T, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Result[Response, JsonError]:
    return Ok(made(try http.json(value, status, headers)))

export fn redirect(url: Union[string, Url], status: int32 = 303, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return made(http.redirect(url, status, headers))

export fn file(path: string, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Result[Response, IoError]:
    return Ok(made(try http.file(path, status, headers)))

export fn stream(source: Callable[Result[Option[list[byte]], Error]], status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    async fn next() -> Result[Option[list[byte]], Error]:
        return source()
    return made(http.stream(next, status, headers))

# Answers one request after the other, until SIGTERM or Ctrl+C.
export fn serve(handler: Callable[Request, Result[Response, Error]] & {Blocking}, host: string = '127.0.0.1', port: int32 = 8080, shared: bool = false, certificate: string = '', key: string = '', max_body: int64 = 10000000, max_clients: int64 = 10000, read_timeout: Duration = time.seconds(30), write_timeout: Duration = time.seconds(30), idle_timeout: Duration = time.seconds(60), finish_within: Duration = time.seconds(30)) -> Result[None, HttpError]:
    let turn = [false]
    async fn answer(asked: http.Request) -> Result[http.Response, Error]:
        # A slow client keeps nobody waiting, because its body is there before its turn comes.
        try await asked.load()
        loop turn.get(0):
            await time.sleep(time.milliseconds(1))
        turn.set(0, true)
        try:
            let answers: list[Result[Response, Error]] = []
            call(lambda => answers.append(handler(Request(asked.method, asked.url, client=asked.client, whole=asked))))
            let answer = try answers.get(0)
            async fn next() -> Result[Option[list[byte]], Error]:
                return Ok(try await answer.whole.read())
            return Ok(http.Response(answer.status, answer.headers, source=next, length=answer.whole.length))
        finally:
            turn.set(0, false)
    return finished(http.serve(answer, host, port, shared, certificate, key, max_body, max_clients, read_timeout, write_timeout, idle_timeout, finish_within))

# The whole answer, so that no connection has to stay open between two calls
async fn loaded(work: Task[Result[http.Response, HttpError]]) -> Result[http.Response, HttpError]:
    let answer = try await work
    try await answer.load()
    return Ok(answer)

export fn request(method: string, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return Client(trust=trust).request(method, url, query, headers, json, form, text, body, timeout, redirects)

export fn get(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return Client(trust=trust).get(url, query, headers, timeout, redirects)

export fn head(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return Client(trust=trust).head(url, query, headers, timeout, redirects)

export fn delete(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return Client(trust=trust).delete(url, query, headers, timeout, redirects)

export fn post(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return Client(trust=trust).post(url, query, headers, json, form, text, body, timeout, redirects)

export fn put(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return Client(trust=trust).put(url, query, headers, json, form, text, body, timeout, redirects)

export fn patch(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return Client(trust=trust).patch(url, query, headers, json, form, text, body, timeout, redirects)

export class Client:
    client: http.Client = http.Client()

    fn new(base: Union[string, Url] = '', headers: Union[MultiMap[string, string], map[string, string]] = {}, trust: string = ''):
        self.client := http.Client(base, headers, trust)

    pub fn request(self, method: string, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        return Ok(made(try finished(loaded(self.client.request(method, url, query, headers, json, form, text, body, timeout, redirects)))))

    pub fn get(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        return Ok(made(try finished(loaded(self.client.get(url, query, headers, timeout, redirects)))))

    pub fn head(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        return Ok(made(try finished(loaded(self.client.head(url, query, headers, timeout, redirects)))))

    pub fn delete(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        return Ok(made(try finished(loaded(self.client.delete(url, query, headers, timeout, redirects)))))

    pub fn post(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        return Ok(made(try finished(loaded(self.client.post(url, query, headers, json, form, text, body, timeout, redirects)))))

    pub fn put(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        return Ok(made(try finished(loaded(self.client.put(url, query, headers, json, form, text, body, timeout, redirects)))))

    pub fn patch(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        return Ok(made(try finished(loaded(self.client.patch(url, query, headers, json, form, text, body, timeout, redirects)))))
