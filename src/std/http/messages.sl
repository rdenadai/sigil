module std.http.messages

import std.encoding as encoding
import std.json as format
import std.path as path_names
import std.url as urls
from std.collections import MultiMap
from std.http.wire import BodyReader, Headers, HttpError, HttpReason, append_all, failed, headers_of, lower
from std.fs import FileInfo
from std.io import IoError, IoReason
from std.json import FromJson, Json, JsonError, ToJson
from std.net import Address
from std.url import Url

# What a program reads into memory at most, unless it says another limit
export const MAX_ANSWER: int64 = 100000000
const PIECE: int32 = 65536

const TYPES: map[string, string] = {
    '.css': 'text/css; charset=utf-8',
    '.csv': 'text/csv; charset=utf-8',
    '.gif': 'image/gif',
    '.gz': 'application/gzip',
    '.htm': 'text/html; charset=utf-8',
    '.html': 'text/html; charset=utf-8',
    '.ico': 'image/x-icon',
    '.jpeg': 'image/jpeg',
    '.jpg': 'image/jpeg',
    '.js': 'text/javascript; charset=utf-8',
    '.json': 'application/json',
    '.md': 'text/markdown; charset=utf-8',
    '.mjs': 'text/javascript; charset=utf-8',
    '.mp3': 'audio/mpeg',
    '.mp4': 'video/mp4',
    '.pdf': 'application/pdf',
    '.png': 'image/png',
    '.svg': 'image/svg+xml',
    '.txt': 'text/plain; charset=utf-8',
    '.wasm': 'application/wasm',
    '.webm': 'video/webm',
    '.webp': 'image/webp',
    '.woff2': 'font/woff2',
    '.xml': 'application/xml',
    '.zip': 'application/zip',
}

# What a request and a response share: headers, and a body that can be read once
export class Message:
    pub headers: Headers
    # The bytes of the body, or -1 when nobody knows how many there will be
    pub length: int64
    data: list[byte]
    reader: Option[BodyReader]
    source: Option[Callable[Task[Result[Option[list[byte]], Error]]]]
    limit: int64
    used: bool = false
    is_loaded: bool = false

    fn new(headers: Headers, length: int64, data: list[byte], reader: Option[BodyReader], source: Option[Callable[Task[Result[Option[list[byte]], Error]]]], limit: int64):
        self.headers = headers
        self.length = length
        self.data = data
        self.reader = reader
        self.source = source
        self.limit = limit

    # Brings the whole body into memory, where it can be read once.
    pub async fn load(self) -> Result[None, HttpError]:
        self.data := try await self.bytes()
        self.is_loaded := true
        self.used := false
        return Ok(None)

    # The next piece of the body, and None at its end
    pub async fn read(self) -> Result[Option[list[byte]], HttpError]:
        let reader = self.reader
        if reader is BodyReader and not self.is_loaded:
            return await reader.next()
        let source = self.source
        if source is Callable[Task[Result[Option[list[byte]], Error]]]:
            return match await source():
                Ok(piece) => Ok(piece)
                Err(error) => Err(failed(HttpReason.InvalidBody, error.message))
        if self.used or self.data.len() == 0:
            return Ok(None)
        self.used := true
        return Ok(self.data)

    pub async fn bytes(self, limit: Option[int64] = None) -> Result[list[byte], HttpError]:
        let most = limit ?? self.limit
        if self.used:
            return Err(failed(HttpReason.InvalidArgument, 'the body was read before'))
        let found: list[byte] = []
        let too_large = self.length > most
        loop not too_large:
            let piece = try await self.read()
            if piece is None:
                break
            append_all(found, piece ?? [])
            too_large := found.len() > most
        self.used := true
        if too_large:
            return Err(self.refuse(413, HttpReason.TooLarge, `the body is longer than {most} bytes`))
        return Ok(found)

    # The body has to be UTF-8. bytes() takes every other one.
    pub async fn text(self, limit: Option[int64] = None) -> Result[string, HttpError]:
        let data = try await self.bytes(limit)
        return match encoding.from_utf8(data):
            Ok(value) => Ok(value)
            Err(error) => Err(self.wrong(error.message))

    pub async fn json(self, limit: Option[int64] = None) -> Result[Json, HttpError]:
        let value = try await self.text(limit)
        return match format.parse_value(value):
            Ok(found) => Ok(found)
            Err(error) => Err(self.wrong(error.message))

    pub async fn json_as[T: FromJson](self, limit: Option[int64] = None) -> Result[T, HttpError]:
        let value = try await self.text(limit)
        return match format.parse_as[T](value):
            Ok(found) => Ok(found)
            Err(error) => Err(self.wrong(error.message))

    fn wrong(self, message: string) -> HttpError:
        return self.refuse(400, HttpReason.InvalidBody, message)

    # A server answers with this status when its handler gives this error back.
    fn refuse(self, status: int32, reason: HttpReason, message: string) -> HttpError:
        let reader = self.reader
        if reader is BodyReader:
            reader.refuse(status, message)
        return failed(reason, message)

export class Request(Message):
    pub method: string
    pub url: Url = Url()
    pub client: Address

    fn new(method: string, address: Union[string, Url], headers: Union[MultiMap[string, string], map[string, string]] = {}, body: Union[string, list[byte]] = '', client: Address = Address { host: '127.0.0.1', port: 0 }, reader: Option[BodyReader] = None, length: int64 = 0, limit: int64 = MAX_ANSWER):
        super(headers_of(headers), reader is None ? data_of(body).len() : length, data_of(body), reader, None, limit)
        self.method = method
        self.url := address_of(address)
        self.client = client

    # The path as text: `/a%20b` is `/a b`. The parts of `url.parts()` also keep an encoded `/` inside a part.
    pub fn path(self) -> string:
        return match urls.decode(self.url.path):
            Ok(path) => path
            Err(_) => self.url.path

export class Response(Message):
    pub status: int32
    # Where the answer came from, after all redirects
    pub url: Url

    fn new(status: int32, headers: Union[MultiMap[string, string], map[string, string]] = {}, body: list[byte] = [], source: Option[Callable[Task[Result[Option[list[byte]], Error]]]] = None, length: int64 = -1, reader: Option[BodyReader] = None, url: Url = Url()):
        super(headers_of(headers), reader is None and source is None ? body.len() : length, body, reader, source, MAX_ANSWER)
        self.status = status
        self.url = url

    pub fn ok(self) -> bool:
        return self.status >= 200 and self.status < 300

fn data_of(body: Union[string, list[byte]]) -> list[byte]:
    return body is string ? encoding.utf8(body) : body

# A path alone is enough for a request that nobody sends.
fn address_of(address: Union[string, Url]) -> Url:
    if address is Url:
        return address
    let start = Url()
    start.scheme := 'http'
    start.host := 'localhost'
    start.port := 80
    start.path := '/'
    return match start.join(address):
        Ok(url) => url
        Err(_) => start

# With this type, unless the headers have one
fn typed(kind: string, headers: Union[MultiMap[string, string], map[string, string]]) -> Headers:
    let found = headers_of(headers)
    if not found.contains('content-type'):
        found.set('content-type', kind)
    return found

export fn text(value: string, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return Response(status, typed('text/plain; charset=utf-8', headers), encoding.utf8(value))

export fn html(value: string, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return Response(status, typed('text/html; charset=utf-8', headers), encoding.utf8(value))

export fn bytes(value: list[byte], status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return Response(status, typed('application/octet-stream', headers), value)

export fn json[T: ToJson](value: T, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Result[Response, JsonError]:
    return Ok(Response(status, typed('application/json', headers), encoding.utf8(try format.dump(value))))

export fn redirect(url: Union[string, Url], status: int32 = 303, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    let found = headers_of(headers)
    found.set('location', url is string ? url : url.to_string())
    return Response(status, found)

export fn stream(source: Callable[Task[Result[Option[list[byte]], Error]]], status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Response:
    return Response(status, typed('application/octet-stream', headers), source=source)

# Opening and reading a file wait for the disk, each time for one piece at most.
export fn file(path: string, status: int32 = 200, headers: Union[MultiMap[string, string], map[string, string]] = {}) -> Result[Response, IoError]:
    let details = try file_details(path)
    # A pipe can wait for ever, and nothing has its size.
    if details.kind != 'file':
        return Err(IoError { reason: IoReason.InvalidArgument, message: `'{path}' is not a file` })
    let opened = try open_file(path, 0)
    let size = try size_of(opened)
    let left = [size]
    async fn next() -> Result[Option[list[byte]], Error]:
        let wanted = left.get(0)
        if wanted == 0:
            return Ok(None)
        let piece = try read_part(opened, wanted < int64(PIECE) ? int32(wanted) : PIECE)
        if piece is None:
            return Err(failed(HttpReason.InvalidBody, `'{path}' became shorter`))
        left.set(0, wanted - (piece ?? []).len())
        return Ok(piece)
    let kind = TYPES.get(lower(path_names.extension(path)), 'application/octet-stream')
    return Ok(Response(status, typed(kind, headers), source=next, length=size))
