module std.http.client

import std.encoding as encoding
import std.json as format
import std.time as time
import std.url as urls
from std.collections import MultiMap
from std.gzip import Decompressor, GzipError
from std.http.forms import FormData, new_boundary, write_form
from std.http.messages import Response
from std.http.wire import BodyEnd, BodyReader, Connection, Head, Headers, HttpError, HttpReason, body_length
from std.http.wire import failed, has_token, head_bytes, headers_of, is_token, lower, open, read_head, refused, append_all, without_start
from std.json import Json
from std.time import Duration, Instant
from std.url import Url

# How long a connection waits for its next request, and how many wait for each server
const IDLE: Duration = time.seconds(30)
const MOST_IDLE: int64 = 100

export async fn request(method: string, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return await Client(trust=trust).request(method, url, query, headers, json, form, text, body, timeout, redirects)

export async fn get(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return await Client(trust=trust).get(url, query, headers, timeout, redirects)

export async fn head(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return await Client(trust=trust).head(url, query, headers, timeout, redirects)

export async fn delete(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return await Client(trust=trust).delete(url, query, headers, timeout, redirects)

export async fn post(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return await Client(trust=trust).post(url, query, headers, json, form, text, body, timeout, redirects)

export async fn put(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return await Client(trust=trust).put(url, query, headers, json, form, text, body, timeout, redirects)

export async fn patch(url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10, trust: string = '') -> Result[Response, HttpError]:
    return await Client(trust=trust).patch(url, query, headers, json, form, text, body, timeout, redirects)

# A connection between two requests
class Waiting:
    pub connection: Connection
    pub since: Instant

    fn new(connection: Connection, since: Instant):
        self.connection = connection
        self.since = since

    pub fn can_be_used(self) -> bool:
        return self.since.elapsed() < IDLE and self.connection.is_quiet()

class Pool:
    waiting: map[string, list[Waiting]] = {}
    # The connections kept since the last look at all of them
    count: int64 = 0

    pub fn take(self, server: string) -> Option[Connection]:
        let waiting = self.waiting.get(server, [])
        loop waiting.len() > 0:
            let last = waiting.pop()
            if last is Waiting:
                if last.can_be_used():
                    return last.connection
        return None

    pub fn keep(self, server: string, connection: Connection) -> None:
        let waiting = self.waiting.get(server, [])
        if connection.is_quiet() and waiting.len() < MOST_IDLE:
            waiting.append(Waiting(connection, time.monotonic()))
            self.waiting.set(server, waiting)
            self.count += 1
            if self.count >= MOST_IDLE:
                self.drop_old()

    # A server that nobody asks again would keep its connections.
    fn drop_old(self) -> None:
        self.count := 0
        for server in self.waiting.keys():
            let good: list[Waiting] = []
            for each in self.waiting.get(server, []):
                if each.can_be_used():
                    good.append(each)
            if good.len() > 0:
                self.waiting.set(server, good)
            else:
                let _ = self.waiting.remove(server)

export class Client:
    base: Union[string, Url]
    shared: Headers = Headers()
    trust: string
    pool: Pool = Pool()

    fn new(base: Union[string, Url] = '', headers: Union[MultiMap[string, string], map[string, string]] = {}, trust: string = ''):
        self.base = base
        self.trust = trust
        self.shared := headers_of(headers)

    pub fn get(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Task[Result[Response, HttpError]]:
        return self.request('GET', url, query, headers, timeout=timeout, redirects=redirects)

    pub fn head(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Task[Result[Response, HttpError]]:
        return self.request('HEAD', url, query, headers, timeout=timeout, redirects=redirects)

    pub fn delete(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Task[Result[Response, HttpError]]:
        return self.request('DELETE', url, query, headers, timeout=timeout, redirects=redirects)

    pub fn post(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Task[Result[Response, HttpError]]:
        return self.request('POST', url, query, headers, json, form, text, body, timeout, redirects)

    pub fn put(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Task[Result[Response, HttpError]]:
        return self.request('PUT', url, query, headers, json, form, text, body, timeout, redirects)

    pub fn patch(self, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Task[Result[Response, HttpError]]:
        return self.request('PATCH', url, query, headers, json, form, text, body, timeout, redirects)

    pub async fn request(self, method: string, url: Union[string, Url], query: Union[MultiMap[string, string], map[string, string]] = {}, headers: Union[MultiMap[string, string], map[string, string]] = {}, json: Json = None, form: Option[Union[MultiMap[string, string], map[string, string], FormData]] = None, text: Option[string] = None, body: Option[list[byte]] = None, timeout: Duration = time.seconds(30), redirects: int32 = 10) -> Result[Response, HttpError]:
        if not is_token(method):
            return Err(failed(HttpReason.InvalidArgument, 'the method is wrong'))
        let deadline = time.monotonic().plus(timeout)
        let address = try self.address_of(url)
        for pair in headers_of(query).to_list():
            address.query.add(pair.key, pair.value)
        let content = try content_of(json, form, text, body)
        let message = Outgoing(method, address, self.shared.clone(), content.data)
        if self.base != '' and not is_same_server(try parsed(self.base), address):
            message.forget_secrets()
        if content.kind != '':
            message.headers.set('content-type', content.kind)
        put_all(message.headers, headers_of(headers))
        let left = redirects
        loop:
            let answer = try await self.exchange(message, deadline)
            let place = answer.headers.get('location')
            if place is None or left == 0 or not is_redirect(answer.status):
                if redirects > 0 and left == 0 and is_redirect(answer.status) and place is not None:
                    return Err(failed(HttpReason.TooManyRedirects, `more than {redirects} redirects`))
                return Ok(answer)
            left -= 1
            try message.follow(answer.status, place ?? '')
            await throw_away(answer)

    fn address_of(self, url: Union[string, Url]) -> Result[Url, HttpError]:
        if url is Url:
            return linked(url, '')
        if self.base == '':
            return parsed(url)
        return linked(try parsed(self.base), url)

    # A server can close a connection that waits just when the next request goes out. So one that may come twice
    # goes out again, over a new connection.
    async fn exchange(self, message: Outgoing, deadline: Instant) -> Result[Response, HttpError]:
        let kept = self.pool.take(message.server())
        if kept is Connection:
            let answer = await self.send(message, kept, deadline)
            let again = match answer:
                Ok(_) => false
                Err(error) => error.reason == HttpReason.Connection and message.can_repeat()
            if not again:
                return answer
        let left = deadline.since(time.monotonic())
        return await self.send(message, try await open(message.url, self.trust, left), deadline)

    async fn send(self, message: Outgoing, connection: Connection, deadline: Instant) -> Result[Response, HttpError]:
        connection.deadline := deadline
        let sent = await connection.write(try message.bytes())
        # A server that refuses a large body can answer and close before the end of it.
        let head = try first_of(sent, await read_answer(connection))
        let status = int32(head.start.split(' ').get(1))
        let length = try body_length(head.headers)
        if message.method == 'HEAD' or status == 204 or status == 304:
            length := 0
        let kind = length == -1 ? BodyEnd.Chunks : length == -2 ? BodyEnd.Closed : BodyEnd.Length
        let reader = BodyReader(connection, kind, length < 0 ? 0 : length)
        let can_stay = head.start.starts_with('HTTP/1.1') and not has_token(head.headers, 'connection', 'close')
        if can_stay and kind != BodyEnd.Closed:
            let server = message.server()
            let pool = self.pool
            reader.at_end := lambda => pool.keep(server, connection)
            if reader.ended:
                pool.keep(server, connection)
        let is_packed = lower(head.headers.get('content-encoding', '')) == 'gzip' and message.takes_gzip() and not reader.ended
        if is_packed:
            reader.unpack := unpacking()
            let _ = head.headers.remove('content-encoding')
            let _ = head.headers.remove('content-length')
        return Ok(Response(status, head.headers, length=is_packed or length < 0 ? -1 : length, reader=reader, url=message.url))

fn unpacking() -> Callable[Option[list[byte]], Result[list[byte], HttpError]]:
    # A body has its own limit, which counts the plain bytes.
    let unzip = Decompressor(limit=9223372036854775807)
    let count = [0]
    return lambda piece => unpacked(unzip, count, piece)

fn unpacked(unzip: Decompressor, count: list[int32], piece: Option[list[byte]]) -> Result[list[byte], HttpError]:
    if piece is list[byte]:
        count.set(0, 1)
        return with_plain(unzip.add(piece))
    # A body without any byte is empty, and not incomplete.
    if count.get(0) == 0:
        return Ok([])
    return match unzip.finish():
        Ok(_) => Ok([])
        Err(error) => Err(refused(error.message))

fn with_plain(plain: Result[list[byte], GzipError]) -> Result[list[byte], HttpError]:
    return match plain:
        Ok(data) => Ok(data)
        Err(error) => Err(refused(error.message))

# A body and its content-type, or an empty one without a body
class Content:
    pub kind: string
    pub data: Option[list[byte]]

    fn new(kind: string, data: Option[list[byte]]):
        self.kind = kind
        self.data = data

fn content_of(json: Json, form: Option[Union[MultiMap[string, string], map[string, string], FormData]], text: Option[string], body: Option[list[byte]]) -> Result[Content, HttpError]:
    let count = 0
    for is_given in [json is not None, form is not None, text is not None, body is not None]:
        count += is_given ? 1 : 0
    if count > 1:
        return Err(failed(HttpReason.InvalidArgument, 'a request has one of json, form, text, and body'))
    if json is not None:
        return match format.dump(json):
            Ok(value) => Ok(Content('application/json', encoding.utf8(value)))
            Err(error) => Err(failed(HttpReason.InvalidArgument, error.message))
    if form is FormData:
        let boundary = try new_boundary()
        return Ok(Content(`multipart/form-data; boundary={boundary}`, try write_form(form, boundary)))
    if form is not None:
        return Ok(Content('application/x-www-form-urlencoded', encoding.utf8(urls.query(form ?? {}))))
    if text is string:
        return Ok(Content('text/plain; charset=utf-8', encoding.utf8(text)))
    return Ok(Content(body is None ? '' : 'application/octet-stream', body))

# A request that goes out, and where to
class Outgoing:
    pub method: string
    pub url: Url
    pub headers: Headers
    body: Option[list[byte]]

    fn new(method: string, url: Url, headers: Headers, body: Option[list[byte]]):
        self.method = method
        self.url = url
        self.headers = headers
        self.body = body

    pub fn server(self) -> string:
        return `{self.url.scheme}://{self.url.host}:{self.url.port}`

    # A program that names an encoding itself gets the bytes as they come.
    pub fn takes_gzip(self) -> bool:
        return not self.headers.contains('accept-encoding')

    pub fn can_repeat(self) -> bool:
        return ['GET', 'HEAD', 'PUT', 'DELETE', 'OPTIONS'].contains(self.method)

    # And the host, which is the name of that server
    pub fn forget_secrets(self) -> None:
        for name in ['authorization', 'cookie', 'proxy-authorization', 'host']:
            let _ = self.headers.remove(name)

    # Goes to the place that an answer names.
    pub fn follow(self, status: int32, place: string) -> Result[None, HttpError]:
        let next = try redirected(self.url, place)
        if self.url.scheme == 'https' and next.scheme != 'https':
            return Err(failed(HttpReason.BadUrl, 'a redirect from https to a connection that is not safe'))
        if not is_same_server(self.url, next):
            self.forget_secrets()
        self.url := next
        if self.method != 'HEAD' and (status == 303 or status <= 302 and self.method == 'POST'):
            self.method := 'GET'
            self.body := None
            for name in ['content-type', 'content-encoding', 'content-language', 'content-location']:
                let _ = self.headers.remove(name)
        return Ok(None)

    pub fn bytes(self) -> Result[list[byte], HttpError]:
        let headers = Headers()
        let at_port = `:{self.url.port}`
        let host = self.url.host.contains(':') ? `[{self.url.host}]` : self.url.host
        headers.set('host', self.url.port == (self.url.scheme == 'https' ? 443 : 80) ? host : `{host}{at_port}`)
        headers.set('user-agent', 'sigil')
        headers.set('accept', '*/*')
        headers.set('accept-encoding', 'gzip')
        if self.url.user != '' or self.url.password != '':
            let secret = encoding.base64(encoding.utf8(`{self.url.user}:{self.url.password}`))
            headers.set('authorization', `Basic {secret}`)
        put_all(headers, self.headers)
        let _ = headers.remove('transfer-encoding')
        let _ = headers.remove('content-length')
        let body = self.body ?? []
        if self.body is not None or ['POST', 'PUT', 'PATCH'].contains(self.method):
            headers.set('content-length', `{body.len()}`)
        # `//h` keeps a path that starts with two slashes apart from the host.
        let address = Url()
        address.host := 'h'
        address.path := self.url.path.starts_with('/') ? self.url.path : `/{self.url.path}`
        address.query := self.url.query
        let data = try head_bytes(`{self.method} {without_start(address.to_string(), 3)} HTTP/1.1`, headers)
        append_all(data, body)
        return Ok(data)

# Each name of the others takes the place of the same name.
fn put_all(headers: Headers, others: Headers) -> None:
    for header in others.to_list():
        let _ = headers.remove(header.key)
    for header in others.to_list():
        headers.add(header.key, header.value)

fn parsed(text: Union[string, Url]) -> Result[Url, HttpError]:
    if text is Url:
        return Ok(text)
    return match urls.parse(text):
        Ok(url) => Ok(url)
        Err(error) => Err(failed(HttpReason.BadUrl, error.message))

fn linked(base: Url, reference: string) -> Result[Url, HttpError]:
    return match base.join(reference):
        Ok(url) => Ok(url)
        Err(error) => Err(failed(HttpReason.BadUrl, error.message))

# Whether what is a secret for one is for the other, too: the same place, or its safe door
fn is_same_server(first: Url, second: Url) -> bool:
    let is_upgrade = first.scheme == 'http' and first.port == 80 and second.scheme == 'https' and second.port == 443
    return first.host == second.host and (is_upgrade or first.scheme == second.scheme and first.port == second.port)

fn redirected(from_url: Url, place: string) -> Result[Url, HttpError]:
    return match from_url.join(place):
        Ok(url) => Ok(url)
        Err(error) => Err(refused(`a redirect to a wrong URL: {error.message}`))

fn is_redirect(status: int32) -> bool:
    return [301, 302, 303, 307, 308].contains(status)

# The error of an answer that did not come, unless the request could not even go out
fn first_of(sent: Result[None, HttpError], answer: Result[Head, HttpError]) -> Result[Head, HttpError]:
    return match answer:
        Ok(head) => Ok(head)
        Err(error) => match sent:
            Ok(_) => Err(error)
            Err(earlier) => Err(earlier)

async fn read_answer(connection: Connection) -> Result[Head, HttpError]:
    loop:
        let head = try await read_head(connection)
        let words = head.start.split(' ')
        if not head.start.starts_with('HTTP/1.') or words.len() < 2 or not is_status(words.get(1)):
            return Err(refused('the answer is not HTTP/1.1'))
        if words.get(1) == '101':
            return Err(refused('the server changed to another protocol'))
        if not words.get(1).starts_with('1'):
            return Ok(head)

fn is_status(text: string) -> bool:
    for digit in encoding.utf8(text):
        if digit < b'0' or digit > b'9':
            return false
    return text.len() == 3 and not text.starts_with('0')

# So the connection can take the next request
async fn throw_away(answer: Response) -> None:
    if answer.length >= 0 and answer.length <= 65536:
        let _ = await answer.bytes()
