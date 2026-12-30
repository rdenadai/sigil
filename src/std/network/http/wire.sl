module std.network.http.wire

import std.formats.encoding as encoding
import std.network.net as net
import std.chrono.time as time
from std.data.collections import MultiMap
from std.network.net import NetError, TcpStream
from std.chrono.time import Duration, Instant
from std.formats.url import Url

# The messages of HTTP/1.1 as they go over a connection. The client and the server share this file.

export enum HttpReason:
    BadUrl
    InvalidArgument
    Connection
    Timeout
    TooLarge
    TooManyRedirects
    BadMessage
    InvalidBody

export record HttpError:
    reason: HttpReason
    message: string

export const MAX_LINE: int64 = 8192
export const MAX_HEADERS: int64 = 65536
const MAX_NAMES: int64 = 200
const PIECE: int64 = 65536
# How much of a packed body becomes plain at once. A byte gives up to 1032, and the limit of a body sees them after
# that.
const PACKED_PIECE: int64 = 4096
# The size of a chunk and what follows it, which nobody reads and no limit of a body counts
const MAX_SIZE_LINE: int64 = 256

# What a caller writes for headers, a query and the fields of a form
export type Fields = Union[MultiMap[string, string], map[string, string]]

# A MultiMap whose names ignore the case. They are in lower case.
@derive(Cloneable)
export class Headers(MultiMap[string, string]):
    fn new(items: map[string, list[string]] = {}):
        super(items)

    pub override fn contains(self, key: string) -> bool:
        return super.contains(lower(key))

    pub override fn add(self, key: string, value: string) -> None:
        super.add(lower(key), value)

    pub override fn get(self, key: string) -> Option[string]:
        return super.get(lower(key))

    override fn get_or(self, key: string, fallback: string) -> string:
        return self.get(key) ?? fallback

    pub override fn get_all(self, key: string) -> list[string]:
        return super.get_all(lower(key))

    pub override fn set(self, key: string, value: string) -> None:
        super.set(lower(key), value)

    pub override fn remove(self, key: string) -> list[string]:
        return super.remove(lower(key))

export fn headers_of(values: Fields) -> Headers:
    let found = Headers()
    add_fields(found, values)
    return found

export fn add_fields(headers: Headers, values: Fields) -> None:
    if values is map[string, string]:
        for name, value in values:
            headers.add(name, value)
    else:
        for header in values.to_list():
            headers.add(header.key, header.value)

# Most names are in lower case already, and then they need no copy.
export pure fn lower(text: string) -> string:
    let has_capital = false
    for letter in text:
        if c'A' <= letter <= c'Z':
            has_capital := true
            break
    if not has_capital:
        return text
    let data = encoding.utf8(text)
    for at in 0..data.len():
        let letter = data.get(at)
        if letter >= b'A' and letter <= b'Z':
            data.set(at, byte(letter | 0x20))
    return encoding.from_utf8_lossy(data)

export fn failed(reason: HttpReason, message: string) -> HttpError:
    return HttpError { reason: reason, message: message }

export fn refused(message: string) -> HttpError:
    return failed(HttpReason.BadMessage, message)

fn lost(error: NetError) -> HttpError:
    return failed(HttpReason.Connection, error.message)

# The only place that makes a connection. `trust` is that of net.connect.
export async fn open(url: Url, trust: string, limit: Duration) -> Result[Connection, HttpError]:
    if url.scheme == 'https':
        return Ok(Connection(try await within(net.connect(url.host, url.port, tls=true, trust=trust), limit), limit))
    if url.scheme != 'http':
        return Err(failed(HttpReason.BadUrl, `expected a URL that starts with http:// or https:// and not '{url.scheme}'`))
    return Ok(Connection(try await within(net.connect(url.host, url.port), limit), limit))

async fn within[T](work: Task[Result[T, NetError]], limit: Duration) -> Result[T, HttpError]:
    return match await time.timeout(work, limit):
        Ok(result) => with_reason(result)
        Err(_) => Err(failed(HttpReason.Timeout, 'the other side took too long'))

export fn with_reason[T](result: Result[T, NetError]) -> Result[T, HttpError]:
    return match result:
        Ok(value) => Ok(value)
        Err(error) => Err(lost(error))

export class Connection:
    stream: TcpStream
    # The bytes that have arrived. Those before `at` are used.
    data: list[byte] = []
    at: int64 = 0
    # For each wait, unless there is one deadline for several of them
    pub limit: Duration
    pub deadline: Option[Instant] = None

    fn new(stream: TcpStream, limit: Duration):
        self.stream = stream
        self.limit = limit

    fn left(self) -> Duration:
        let deadline = self.deadline
        if deadline is Instant:
            return deadline.since(time.monotonic())
        return self.limit

    # Waits for bytes that nobody has used. False when the other side has finished.
    pub async fn wait(self) -> Result[bool, HttpError]:
        return Ok(self.at < self.data.len() or try await self.more())

    async fn more(self) -> Result[bool, HttpError]:
        # A client can be quiet for long, and there are many of them.
        if self.at != 0 and self.at == self.data.len():
            self.data := []
            self.at := 0
        let found = try await within(net.read(self.stream, int32(PIECE)), self.left())
        if found is None:
            return Ok(false)
        if self.at == self.data.len():
            # The runtime gives this read its own list.
            self.data := found
        else:
            let rest: list[byte] = []
            append_bytes(rest, self.data, self.at, self.data.len())
            append_bytes(rest, found, 0, found.len())
            self.data := rest
        self.at := 0
        return Ok(true)

    # A line without its end, which has to be CR and LF: some programs end a line at a single one, and others do not.
    pub async fn line(self, limit: int64) -> Result[string, HttpError]:
        let searched: int64 = 0
        loop:
            let end = line_end(self.data, self.at + searched)
            if end >= 0 and end - self.at <= limit:
                let start = self.at
                self.at := end + 1
                return line_at(self.data, start, end)
            searched := self.data.len() - self.at
            if searched > limit:
                return Err(failed(HttpReason.TooLarge, `a line is longer than {limit} bytes`))
            if not try await self.more():
                return Err(failed(HttpReason.Connection, 'the connection ended in the middle of a message'))

    # The next bytes, at most `count` of them, and None at the end
    pub async fn piece(self, count: int64) -> Result[Option[list[byte]], HttpError]:
        if not try await self.wait():
            return Ok(None)
        let found: list[byte] = []
        let end = self.data.len() - self.at > count ? self.at + count : self.data.len()
        append_bytes(found, self.data, self.at, end)
        self.at := end
        return Ok(found)

    pub async fn write(self, data: list[byte]) -> Result[None, HttpError]:
        if data.len() <= PIECE:
            return await within(net.write(self.stream, data), self.left())
        let at: int64 = 0
        loop at < data.len():
            let part: list[byte] = []
            append_bytes(part, data, at, at + PIECE > data.len() ? data.len() : at + PIECE)
            try await within(net.write(self.stream, part), self.left())
            at += PIECE
        return Ok(None)

    pub async fn close(self) -> None:
        self.deadline := None
        let _ = await within(net.close(self.stream), self.limit)

    pub fn scheme(self) -> string:
        return is_secure(self.stream) ? 'https' : 'http'

    # Whether the connection can take the next request: nobody has closed it, and nothing has come without a question.
    pub fn is_quiet(self) -> bool:
        return self.at == self.data.len() and is_silent(self.stream)

# The next end of a line, or -1
export fn next_line(data: list[byte], start: int64) -> int64:
    return line_end(data, start)

# The line up to its end at `end`, without the CR in front of it
export fn line_at(data: list[byte], start: int64, end: int64) -> Result[string, HttpError]:
    if end == start or data.get(end - 1) != b'\r':
        return Err(refused('a line ends without CR'))
    for place in start..end - 1:
        let letter = data.get(place)
        if int32(letter) < 32 and letter != b'\t' or int32(letter) == 127:
            return Err(refused('a line has a control character'))
    return Ok(text_between(data, start, end - 1))

# The first line and the headers of a message
export class Head:
    pub start: string
    pub headers: Headers

    fn new(start: string, headers: Headers):
        self.start = start
        self.headers = headers

export async fn read_head(connection: Connection) -> Result[Head, HttpError]:
    # Some clients send an empty line after a body.
    let start = try await connection.line(MAX_LINE)
    if start == '':
        start := try await connection.line(MAX_LINE)
    let headers = Headers()
    let left = MAX_HEADERS
    let count: int64 = 0
    loop:
        let line = try await connection.line(left)
        if line == '':
            return Ok(Head(start, headers))
        # Names that share their place in the map make each one slower than the last.
        count += 1
        if count > MAX_NAMES:
            return Err(failed(HttpReason.TooLarge, `more than {MAX_NAMES} headers`))
        left -= encoding.utf8(line).len() + 2
        try add_header(headers, line)

export fn add_header(headers: Headers, line: string) -> Result[None, HttpError]:
    let colon = line.find(':') ?? -1
    let data = encoding.utf8(line)
    # A space before the colon, or at the start for a line that goes on, is no part of a name.
    if colon < 1 or not is_token(text_between(data, 0, colon)):
        return Err(refused('a header has a wrong name'))
    headers.add(text_between(data, 0, colon), trimmed(data, colon + 1))
    return Ok(None)

# HTTP has two kinds of blanks. With the others of Unicode, a length means nothing to the program in front of this one.
export fn trimmed(data: list[byte], from_place: int64) -> string:
    let start = from_place
    let end = data.len()
    loop start < end and is_blank(data.get(start)):
        start += 1
    loop start < end and is_blank(data.get(end - 1)):
        end -= 1
    return text_between(data, start, end)

export pure fn is_blank(letter: byte) -> bool:
    return letter == b' ' or letter == b'\t'

export pure fn is_token(text: string) -> bool:
    return is_token_data(encoding.utf8(text))

pure fn is_token_data(data: list[byte]) -> bool:
    for letter in data:
        let small = byte(letter | 0x20)
        let plain = small >= b'a' and small <= b'z' or letter >= b'0' and letter <= b'9'
        if not plain:
            let punctuation = match letter:
                b'!' or b'#' or b'$' or b'%' or b'&' or b'\'' or b'*' => true
                b'+' or b'-' or b'.' or b'^' or b'_' or b'`' or b'|' or b'~' => true
                _ => false
            if not punctuation:
                return false
    return data.len() > 0

# How a message shows where its body ends
export enum BodyEnd:
    Length
    Chunks
    Closed

export class BodyReader:
    connection: Connection
    kind: BodyEnd
    # The bytes until the end of the body, or of the chunk
    left: int64 = 0
    in_chunk: bool = false
    pub ended: bool = false
    # The status for a body that the program refused, or 0
    pub refused: int32 = 0
    pub why: string = ''
    # The client waits for a word before it sends the body.
    pub asks_first: bool = false
    pub at_end: Option[Callable[None]] = None
    # Gives the plain bytes of a piece. None at the end asks whether something is missing.
    pub unpack: Option[Callable[Option[list[byte]], Result[list[byte], HttpError]]] = None
    # What came and is still packed, from `packed_at` on
    packed: list[byte] = []
    packed_at: int64 = 0

    fn new(connection: Connection, kind: BodyEnd, length: int64 = 0):
        self.connection = connection
        self.kind = kind
        self.left := length
        self.ended := kind == BodyEnd.Length and length == 0

    # Whether the rest is small enough to throw it away
    pub fn is_short(self) -> bool:
        return self.ended or not self.asks_first and self.kind == BodyEnd.Length and self.left <= PIECE

    pub fn refuse(self, status: int32, message: string) -> None:
        self.refused := status
        self.why := message

    pub async fn next(self) -> Result[Option[list[byte]], HttpError]:
        let unpack = self.unpack
        if unpack is Callable[Option[list[byte]], Result[list[byte], HttpError]]:
            loop:
                if self.packed_at == self.packed.len():
                    let found = try await self.next_packed()
                    if found is None:
                        let _ = try unpack(None)
                        return Ok(None)
                    self.packed := found
                    self.packed_at := 0
                let part: list[byte] = []
                let end = min(self.packed_at + PACKED_PIECE, self.packed.len())
                append_bytes(part, self.packed, self.packed_at, end)
                self.packed_at := end
                let plain = try unpack(part)
                # The first bytes of a text can be too few to read any of it.
                if plain.len() > 0:
                    return Ok(plain)
        return await self.next_packed()

    async fn next_packed(self) -> Result[Option[list[byte]], HttpError]:
        let was_ended = self.ended
        let found = await self.piece()
        let at_end = self.at_end
        if self.ended and not was_ended and at_end is Callable[None]:
            self.at_end := None
            at_end()
        match found:
            Ok(_) => None
            Err(error) => self.refuse(error.reason == HttpReason.Timeout ? 408 : 400, error.message)
        return found

    async fn piece(self) -> Result[Option[list[byte]], HttpError]:
        if self.ended:
            return Ok(None)
        if self.asks_first:
            self.asks_first := false
            try await self.connection.write(encoding.utf8('HTTP/1.1 100 Continue\r\n\r\n'))
        if self.kind == BodyEnd.Chunks and self.left == 0:
            try await self.next_chunk()
            if self.ended:
                return Ok(None)
        let found = try await self.connection.piece(self.kind == BodyEnd.Closed ? PIECE : self.left)
        if found is None:
            if self.kind == BodyEnd.Closed:
                self.ended := true
                return Ok(None)
            return Err(failed(HttpReason.Connection, 'the connection ended in the middle of a body'))
        if self.kind != BodyEnd.Closed:
            self.left -= found.len()
            self.ended := self.kind == BodyEnd.Length and self.left == 0
        return Ok(found)

    async fn next_chunk(self) -> Result[None, HttpError]:
        if self.in_chunk and (try await self.connection.line(2)) != '':
            return Err(refused('a chunk is longer than its size'))
        self.in_chunk := true
        self.left := try chunk_size(try await self.connection.line(MAX_SIZE_LINE))
        if self.left == 0:
            # The headers after the last chunk come too late for everybody who used the others.
            let left = MAX_HEADERS
            loop:
                let line = try await self.connection.line(left)
                if line == '':
                    break
                left -= encoding.utf8(line).len() + 2
            self.ended := true
        return Ok(None)

fn chunk_size(line: string) -> Result[int64, HttpError]:
    let digits = line.split(';').get(0)
    let size: int64 = 0
    if digits == '' or digits.len() > 15:
        return Err(refused('a chunk has a wrong size'))
    for letter in encoding.utf8(digits):
        let small = byte(letter | 0x20)
        if letter >= b'0' and letter <= b'9':
            size := size * 16 + int64(letter - b'0')
        else if small >= b'a' and small <= b'f':
            size := size * 16 + int64(small - b'a') + 10
        else:
            return Err(refused('a chunk has a wrong size'))
    return Ok(size)

# Whether a header that is a list has this word
export fn has_token(headers: Headers, name: string, token: string) -> bool:
    for value in headers.get_all(name):
        for word in value.split(','):
            if lower(trimmed(encoding.utf8(word), 0)) == token:
                return true
    return false

# The length that the headers give, or -1 for a body in chunks, or -2 for none of them. What two programs could read
# in two ways is an error, also when both lengths are the same.
export fn body_length(headers: Headers) -> Result[int64, HttpError]:
    let codings = headers.get_all('transfer-encoding')
    let lengths = headers.get_all('content-length')
    if codings.len() > 0:
        if lengths.len() > 0:
            return Err(refused('a message has a length and chunks'))
        if codings.len() > 1 or lower(codings.get(0)) != 'chunked':
            return Err(refused('a message has a transfer-encoding other than chunked'))
        return Ok(-1)
    if lengths.len() == 0:
        return Ok(-2)
    let length: int64 = 0
    let digits = lengths.get(0)
    if lengths.len() > 1 or digits == '' or digits.len() > 18:
        return Err(refused('a message has a wrong content-length'))
    for digit in encoding.utf8(digits):
        if digit < b'0' or digit > b'9':
            return Err(refused('a message has a wrong content-length'))
        length := length * 10 + int64(digit - b'0')
    return Ok(length)

# The first line and the headers as bytes. A name or a value that would end its line is an error.
export fn head_bytes(start: string, headers: Headers) -> Result[list[byte], HttpError]:
    let found = encoding.utf8(start)
    found.append(b'\r')
    found.append(b'\n')
    for header in headers.to_list():
        let name = encoding.utf8(header.key)
        if not is_token_data(name):
            return Err(failed(HttpReason.InvalidArgument, 'the name of a header is wrong'))
        let value = encoding.utf8(header.value)
        for letter in value:
            if int32(letter) < 32 and letter != b'\t' or int32(letter) == 127:
                return Err(failed(HttpReason.InvalidArgument, `the header '{header.key}' has a line end or another control character`))
        append_all(found, name)
        found.append(b':')
        found.append(b' ')
        append_all(found, value)
        found.append(b'\r')
        found.append(b'\n')
    found.append(b'\r')
    found.append(b'\n')
    return Ok(found)

export fn chunk_of(data: list[byte]) -> list[byte]:
    let digits = ''
    let size = data.len()
    loop size > 0:
        digits := `{encoding.hex([byte(size & 255)])}{digits}`
        size := size >> 8
    let found = encoding.utf8(`{digits}\r\n`)
    append_bytes(found, data, 0, data.len())
    found.append(b'\r')
    found.append(b'\n')
    return found

export fn append_all(target: list[byte], data: list[byte]) -> None:
    append_bytes(target, data, 0, data.len())

export fn bytes_between(data: list[byte], start: int64, end: int64) -> list[byte]:
    let found: list[byte] = []
    append_bytes(found, data, start, end)
    return found

export fn without_start(text: string, count: int64) -> string:
    let data = encoding.utf8(text)
    return text_between(data, count, data.len())
