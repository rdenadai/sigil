module std.network.http.server

import std.formats.encoding as encoding
import std.network.net as net
import std.system.process as process
import std.chrono.time as time
import std.formats.url as urls
from std.network.http.messages import Request, Response, text
from std.network.http.wire import BodyEnd, BodyReader, Connection, Head, Headers, HttpError, HttpReason, append_all
from std.network.http.wire import body_length, chunk_of, failed, has_token, head_bytes, is_token, read_head, refused
from std.network.http.wire import with_reason
from std.network.net import Address, NetError, NetReason, TcpListener, TcpStream
from std.chrono.time import Duration
from std.formats.url import Url

# How long a client whose message was not read to its end has to take the answer
const LINGER: Duration = time.seconds(2)
# How many Tasks accept clients at the same time
const ACCEPTS: int64 = 16
const DAYS = ['Thu', 'Fri', 'Sat', 'Sun', 'Mon', 'Tue', 'Wed']
const MONTHS = ['Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb']
const SHORT_TEXTS: map[int32, string] = {
    400: 'bad request',
    408: 'the request took too long',
    413: 'the body is too large',
    431: 'the headers are too large',
    500: 'internal error',
}

# Answers requests until SIGTERM or Ctrl+C, and then finishes the last answers.
export async fn serve(handler: Callable[Request, Task[Result[Response, Error]]], host: string = '127.0.0.1', port: int32 = 8080, shared: bool = false, certificate: string = '', key: string = '', max_body: int64 = 10000000, max_clients: int64 = 10000, read_timeout: Duration = time.seconds(30), write_timeout: Duration = time.seconds(30), idle_timeout: Duration = time.seconds(60), finish_within: Duration = time.seconds(30)) -> Result[None, HttpError]:
    let is_plain = certificate == '' and key == ''
    let listener = try with_reason(await (is_plain ? net.listen(host, port, shared) : listen_with_tls(host, port, shared, certificate, key)))
    let watching = spawn(stop_when_asked(listener))
    try:
        return await serve_on(handler, listener, max_body, max_clients, read_timeout, write_timeout, idle_timeout, finish_within)
    finally:
        cancel(watching)
        net.stop(listener)

# The compiler keeps one of these two (src/unused_std.py): only a program with the word `certificate` links OpenSSL.
async fn listen_with_tls(host: string, port: int32, shared: bool, certificate: string, key: string) -> Result[TcpListener, NetError]:
    return await net.listen(host, port, shared, certificate=certificate, key=key)

async fn listen_without_tls(host: string, port: int32, shared: bool, certificate: string, key: string) -> Result[TcpListener, NetError]:
    return Err(NetError { reason: NetReason.InvalidArgument, message: 'listen: name the arguments, as in certificate=...' })

async fn stop_when_asked(listener: TcpListener) -> None:
    let _ = await process.wait_for_stop()
    net.stop(listener)

# The same with a listener of the program, until something stops it
export async fn serve_on(handler: Callable[Request, Task[Result[Response, Error]]], listener: TcpListener, max_body: int64 = 10000000, max_clients: int64 = 10000, read_timeout: Duration = time.seconds(30), write_timeout: Duration = time.seconds(30), idle_timeout: Duration = time.seconds(60), finish_within: Duration = time.seconds(30)) -> Result[None, HttpError]:
    if max_clients < 1:
        return Err(failed(HttpReason.InvalidArgument, 'max_clients must be at least 1'))
    return await Server(handler, max_body, max_clients, read_timeout, write_timeout, idle_timeout, finish_within).run(listener)

# One of the max_clients places
class Place:
    pub work: Option[Task[None]] = None
    # Whether the client sends a request or waits for its answer
    pub is_busy: bool = false

    pub fn free(self) -> None:
        let work = self.work
        if work is Task[None]:
            cancel(work)

class Server:
    handler: Callable[Request, Task[Result[Response, Error]]]
    max_body: int64
    max_clients: int64
    read_timeout: Duration
    write_timeout: Duration
    idle_timeout: Duration
    finish_within: Duration
    clients: map[int64, Place] = {}
    stopping: bool = false
    # Each server's event loop owns this cache. Refreshing it never suspends.
    date_second: Option[int64] = None
    date_header: string = ''

    fn new(handler: Callable[Request, Task[Result[Response, Error]]], max_body: int64, max_clients: int64, read_timeout: Duration, write_timeout: Duration, idle_timeout: Duration, finish_within: Duration):
        self.handler = handler
        self.max_body = max_body
        self.max_clients = max_clients
        self.read_timeout = read_timeout
        self.write_timeout = write_timeout
        self.idle_timeout = idle_timeout
        self.finish_within = finish_within

    async fn run(self, listener: TcpListener) -> Result[None, HttpError]:
        try:
            await self.accept_clients(listener)
            self.stopping := true
            let limit = time.monotonic().plus(self.finish_within)
            # A request that has just arrived is still answered.
            await time.sleep(time.milliseconds(10))
            for place in self.clients.values():
                if not place.is_busy:
                    place.free()
            loop self.clients.len() > 0 and time.monotonic() < limit:
                await time.sleep(time.milliseconds(10))
            return Ok(None)
        finally:
            for place in self.clients.values():
                place.free()

    # Several Tasks accept at the same time. With one, each new client waits until all requests that are ready have
    # their answer, so a busy server would let new clients wait for seconds.
    async fn accept_clients(self, listener: TcpListener) -> None:
        let count: int64 = 0
        let asked: list[Task[Result[TcpStream, NetError]]] = []
        try:
            loop is_open(listener) or asked.len() > 0:
                # Each of them has one of the max_clients places already.
                loop is_open(listener) and asked.len() < ACCEPTS and self.clients.len() + asked.len() < self.max_clients:
                    asked.append(spawn(net.accept(listener)))
                if asked.len() == 0:
                    await time.sleep(time.milliseconds(10))
                    continue
                count += 1
                let place = Place()
                # The first one asked first, so it gets the first client.
                let found = await asked.get(0)
                let _ = asked.remove(0)
                match found:
                    Ok(stream) => self.admit(count, place, spawn(self.serve_client(count, place, stream)))
                    Err(error) => await rest_after(error)
        finally:
            for one in asked:
                cancel(one)

    fn admit(self, number: int64, place: Place, work: Task[None]) -> None:
        place.work := work
        self.clients.set(number, place)

    async fn serve_client(self, number: int64, place: Place, stream: TcpStream) -> None:
        let connection = Connection(stream, self.idle_timeout)
        try:
            loop await self.has_request(connection):
                place.is_busy := true
                if not (await self.answer_next(connection, net.peer(stream))) or self.stopping:
                    break
                place.is_busy := false
                connection.limit := self.idle_timeout
            await connection.close()
        finally:
            let _ = self.clients.remove(number)

    # Waits for the first byte of a request. A client that leaves here has nothing to hear.
    async fn has_request(self, connection: Connection) -> bool:
        return match await connection.wait():
            Ok(found) => found
            Err(_) => false

    # Whether the connection can take another request
    async fn answer_next(self, connection: Connection, client: Address) -> bool:
        connection.limit := self.read_timeout
        connection.deadline := time.monotonic().plus(self.read_timeout)
        let found = await read_request(connection, client, self.max_body)
        connection.deadline := None
        return match found:
            Ok(incoming) => await self.answer(connection, incoming)
            Err(error) => await self.turn_away(connection, error)

    async fn answer(self, connection: Connection, incoming: Incoming) -> bool:
        let handler = self.handler
        let answer = await handler(incoming.request)
        let response = match answer:
            Ok(response) => response
            Err(error) => excuse(incoming, error)
        let keep = incoming.keep and not self.stopping and incoming.reader.is_short()
        let head = self.head_of(response, incoming, keep)
        if head.len() == 0:
            log_line(`{incoming.name()}: a wrong status or header`)
            response := short(500)
            head := self.head_of(response, incoming, keep)
        # An interim answer in the middle of this one would be a part of its body.
        incoming.reader.asks_first := false
        connection.limit := self.write_timeout
        let problem = match await send(connection, response, head, incoming):
            Ok(_) => ''
            Err(error) => error.reason == HttpReason.InvalidBody ? error.message : 'lost'
        if problem != '':
            if problem != 'lost':
                log_line(`{incoming.name()}: {problem}`)
            return false
        connection.limit := self.read_timeout
        if keep:
            return await ends(incoming.reader)
        if not incoming.reader.ended or not connection.is_quiet():
            await linger(connection)
        return false

    async fn turn_away(self, connection: Connection, error: HttpError) -> bool:
        if error.reason == HttpReason.Connection:
            return false
        let status = error.reason == HttpReason.Timeout ? 408 : error.reason == HttpReason.TooLarge ? 431 : 400
        let response = short(status)
        let incoming = Incoming(Request('GET', '/'), BodyReader(connection, BodyEnd.Length), false, false)
        connection.limit := self.write_timeout
        let _ = await send(connection, response, self.head_of(response, incoming, false), incoming)
        await linger(connection)
        return false

    # The first line and the headers, or nothing when the handler gave a status or a header that cannot be sent
    fn head_of(self, response: Response, incoming: Incoming, keep: bool) -> list[byte]:
        if response.status < 200 or response.status > 599:
            return []
        let headers = Headers()
        let is_head = incoming.request.method == 'HEAD'
        for header in response.headers.to_list():
            # How the message goes over the connection is not the matter of a handler.
            if header.key != 'connection' and header.key != 'transfer-encoding' and (header.key != 'content-length' or is_head):
                headers.add(header.key, header.value)
        if not has_no_body(response.status) and not headers.contains('content-length'):
            if response.length >= 0:
                headers.set('content-length', `{response.length}`)
            else if incoming.takes_chunks:
                headers.set('transfer-encoding', 'chunked')
        if not keep:
            headers.set('connection', 'close')
        if not headers.contains('date'):
            headers.set('date', self.date())
        return match head_bytes(`HTTP/1.1 {response.status} `, headers):
            Ok(data) => data
            Err(_) => []

    fn date(self) -> string:
        let second = int64(time.now().since_epoch().seconds())
        if self.date_second != second:
            self.date_header := date_text(second)
            self.date_second := second
        return self.date_header

async fn rest_after(error: NetError) -> None:
    if error.reason != NetReason.Closed:
        log_line(`http: {error.message}`)
        await time.sleep(time.milliseconds(100))

class Incoming:
    pub request: Request
    pub reader: BodyReader
    # Whether the client wants to send another request
    pub keep: bool
    pub takes_chunks: bool

    fn new(request: Request, reader: BodyReader, keep: bool, takes_chunks: bool):
        self.request = request
        self.reader = reader
        self.keep = keep
        self.takes_chunks = takes_chunks

    # For the log. The query stays out, because it can have a secret.
    pub fn name(self) -> string:
        return `http: {self.request.method} {self.request.url.path}`

async fn read_request(connection: Connection, client: Address, max_body: int64) -> Result[Incoming, HttpError]:
    let head = try await read_head(connection)
    let words = head.start.split(' ')
    if words.len() != 3 or not is_token(words.get(0)):
        return Err(refused('the first line is not that of a request'))
    let is_new = words.get(2) == 'HTTP/1.1'
    if not is_new and words.get(2) != 'HTTP/1.0':
        return Err(refused('the version is not HTTP/1.1'))
    let hosts = head.headers.get_all('host')
    if hosts.len() > 1 or is_new and hosts.len() == 0:
        return Err(refused('a request needs one host'))
    let length = try body_length(head.headers)
    if length == -1 and not is_new:
        return Err(refused('HTTP/1.0 has no chunks'))
    let url = try url_of(connection.scheme(), words.get(1), hosts.len() == 0 or hosts.get(0) == '' ? 'localhost' : hosts.get(0))
    let reader = BodyReader(connection, length == -1 ? BodyEnd.Chunks : BodyEnd.Length, length < 0 ? 0 : length)
    reader.asks_first := is_new and has_token(head.headers, 'expect', '100-continue')
    let request = Request(words.get(0), url, head.headers, client=client, reader=reader, length=length == -2 ? 0 : length, limit=max_body)
    return Ok(Incoming(request, reader, is_new and not has_token(head.headers, 'connection', 'close'), is_new))

fn url_of(scheme: string, target: string, host: string) -> Result[Url, HttpError]:
    for letter in encoding.utf8(host):
        if letter == b'/' or letter == b'?' or letter == b'#' or letter == b'@' or letter == b'\\':
            return Err(refused('the host is wrong'))
    # No client sends a fragment, a user in front of the host is a trap for the reader, and bytes that are not UTF-8
    # have been replaced here, so two addresses would become one.
    if target.contains('#') or target.contains('\u{FFFD}') or not target.starts_with('/') and target.starts_with(`{scheme}://`) and target.split('?').get(0).split('/').get(2).contains('@'):
        return Err(refused('the address of the request is wrong'))
    let path = target
    let data = encoding.utf8(target)
    for letter in data:
        if is_sent_as_is(letter):
            path := with_escapes(data)
            break
    if path.starts_with('/'):
        path := `{scheme}://{host}{path}`
    else if not path.starts_with(`{scheme}://`):
        return Err(refused('the address of the request is wrong'))
    return match urls.parse(path):
        Ok(url) => Ok(url)
        Err(error) => Err(refused(error.message))

# Browsers send these as they are, but a URL takes them only with a %.
pure fn is_sent_as_is(letter: byte) -> bool:
    return int32(letter) >= 128 or match letter:
        b'"' or b'<' or b'>' or b'[' or b'\\' or b']' or b'^' or b'`' or b'{' or b'|' or b'}' => true
        _ => false

fn with_escapes(data: list[byte]) -> string:
    let found: list[byte] = []
    for letter in data:
        if is_sent_as_is(letter):
            append_all(found, encoding.utf8(`%{encoding.hex([letter])}`))
        else:
            found.append(letter)
    return encoding.from_utf8_lossy(found)

fn short(status: int32) -> Response:
    return text(SHORT_TEXTS.get(status, 'error'), status)

# The answer when the handler has none
fn excuse(incoming: Incoming, error: Error) -> Response:
    let status = incoming.request.status_of(error)
    if status == 500:
        log_line(`{incoming.name()}: {error.message}`)
    # Only the client can correct a wrong body, so it hears what is wrong.
    return status == 400 ? text(error.message, 400) : short(status)

fn has_no_body(status: int32) -> bool:
    return status == 204 or status == 304

async fn send(connection: Connection, response: Response, head: list[byte], incoming: Incoming) -> Result[None, HttpError]:
    if has_no_body(response.status) or incoming.request.method == 'HEAD':
        return await connection.write(head)
    let length = response.length
    # A stream can take long to give its first piece. A body in memory goes out with its headers.
    let waiting = head
    if length < 0:
        try await connection.write(waiting)
        waiting := []
    let sent: int64 = 0
    loop:
        let piece = try await response.read()
        if piece is None:
            break
        sent += piece.len()
        if length >= 0 and sent > length:
            return Err(failed(HttpReason.InvalidBody, 'the body is longer than its length'))
        # An empty chunk would end the body.
        if piece.len() > 0:
            append_all(waiting, length < 0 and incoming.takes_chunks ? chunk_of(piece) : piece)
            try await connection.write(waiting)
            waiting := []
    if sent < length:
        return Err(failed(HttpReason.InvalidBody, 'the body is shorter than its length'))
    if length < 0 and incoming.takes_chunks:
        waiting := encoding.utf8('0\r\n\r\n')
    if waiting.len() > 0:
        try await connection.write(waiting)
    return Ok(None)

# Reads the rest of a short body, which the handler did not want.
async fn ends(reader: BodyReader) -> bool:
    loop not reader.ended:
        let found = match await reader.next():
            Ok(_) => true
            Err(_) => false
        if not found:
            return false
    return true

# A connection that ends with unread bytes can take the answer with it, so they are read and thrown away for a while.
async fn linger(connection: Connection) -> None:
    connection.deadline := time.monotonic().plus(LINGER)
    loop:
        let more = match await connection.piece(65536):
            Ok(piece) => piece is not None
            Err(_) => false
        if not more:
            return

fn two(number: int64) -> string:
    return number < 10 ? `0{number}` : `{number}`

# As in `Sun, 06 Nov 1994 08:49:37 GMT`. The year starts in March here, so that a leap day is its last one.
export fn date_text(seconds: int64) -> string:
    let days = seconds // 86400
    let clock = seconds % 86400
    let since = days + 719468
    let era = since // 146097
    let day = since % 146097
    let year = (day - day // 1460 + day // 36524 - day // 146096) // 365
    let day_of_year = day - (365 * year + year // 4 - year // 100)
    let month = (5 * day_of_year + 2) // 153
    let of_month = day_of_year - (153 * month + 2) // 5 + 1
    let full = year + era * 400 + int64(month >= 10 ? 1 : 0)
    return `{DAYS.get(days % 7)}, {two(of_month)} {MONTHS.get(month)} {full} {two(clock // 3600)}:{two(clock // 60 % 60)}:{two(clock % 60)} GMT`
