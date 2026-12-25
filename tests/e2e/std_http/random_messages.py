"""Random messages of HTTP/1.1, nearly right ones among them, and a small strict reader that says what each one means.

The reader follows RFC 9112 and what docs/lang/std/network/http.md refuses. It shares nothing with std.network.http, so a difference
between the two is an error of one of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from random import Random
from urllib.parse import unquote_to_bytes

MAX_LINE = 8192
MAX_HEADERS = 65536
MAX_NAMES = 200
MAX_SIZE_LINE = 256
SHORT = 65536
TOKEN = re.compile(rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
HOST = re.compile(rb"([A-Za-z0-9\-._~!$&'()*+,;=]+)(?::([0-9]*))?")
SIZE = re.compile(rb"([0-9A-Fa-f]{1,15})(?:;.*)?")
PATH = re.compile(rb"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*")
QUERY = re.compile(rb"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/?]|%[0-9A-Fa-f]{2})*")


class Wrong(Exception):
    """The message has no single meaning."""


class TooLarge(Exception):
    """A line or the headers are too long."""


class Cut(Exception):
    """The bytes end inside of the message."""


@dataclass
class Reader:
    data: bytes
    at: int = 0

    def line(self, limit: int) -> bytes:
        end = self.data.find(b"\n", self.at)
        if end - self.at > limit or end < 0 and len(self.data) - self.at > limit:
            raise TooLarge
        if end < 0:
            raise Cut
        line, self.at = self.data[self.at : end], end + 1
        if not line.endswith(b"\r"):
            raise Wrong
        if re.search(rb"[\x00-\x08\x0a-\x1f\x7f]", line[:-1]):
            raise Wrong
        return line[:-1]

    def take(self, count: int) -> bytes:
        if len(self.data) - self.at < count:
            raise Cut
        self.at += count
        return self.data[self.at - count : self.at]


@dataclass
class Message:
    start: bytes
    headers: list[tuple[bytes, bytes]]
    body: bytes = b""
    length: int = -2  # -1 for chunks, and -2 when no header tells
    host: str = ""
    port: int = 80
    path: str = ""
    query: list[tuple[str, str]] = field(default_factory=list)

    def all(self, name: bytes) -> list[bytes]:
        return [value for key, value in self.headers if key == name]

    def has(self, name: bytes, token: bytes) -> bool:
        return any(token == word.strip(b" \t").lower() for value in self.all(name) for word in value.split(b","))

    @property
    def method(self) -> bytes:
        return self.start.split(b" ")[0]

    def shown(self) -> list[str]:
        """The headers as a MultiMap gives them: the values of a name together, in the place of the first one."""
        names = dict.fromkeys(key for key, _ in self.headers)
        return [f"{name.decode()}={text(value).encode().hex()}" for name in names for value in self.all(name)]


def text(data: bytes) -> str:
    return data.decode("utf-8", "replace")


def read_head(reader: Reader) -> Message:
    start = reader.line(MAX_LINE) or reader.line(MAX_LINE)
    headers = []
    left = MAX_HEADERS
    while line := reader.line(left):
        left -= len(text(line).encode()) + 2
        name, colon, value = line.partition(b":")
        if not colon or not TOKEN.fullmatch(name):
            raise Wrong
        headers.append((name.lower(), value.strip(b" \t")))
        if len(headers) > MAX_NAMES:
            raise TooLarge
    return Message(start, headers)


def find_length(message: Message) -> None:
    codings, lengths = message.all(b"transfer-encoding"), message.all(b"content-length")
    if codings:
        if lengths or [value.lower() for value in codings] != [b"chunked"]:
            raise Wrong
        message.length = -1
    elif lengths:
        if len(lengths) > 1 or not re.fullmatch(rb"[0-9]{1,18}", lengths[0]):
            raise Wrong
        message.length = int(lengths[0])


def read_chunks(reader: Reader) -> bytes:
    body = b""
    while True:
        size = SIZE.fullmatch(reader.line(MAX_SIZE_LINE))
        if size is None:
            raise Wrong
        if (count := int(size[1], 16)) == 0:
            left = MAX_HEADERS
            while line := reader.line(left):
                left -= len(text(line).encode()) + 2
            return body
        body += reader.take(count)
        if reader.line(2) != b"":
            raise Wrong


def read_target(message: Message, target: bytes, host: bytes) -> None:
    if re.search(rb"[/?#@\\]", host) or b"#" in target or "\ufffd" in text(target):
        raise Wrong
    target = re.sub(rb'[\x80-\xff"<>\[\\\]^`{|}]', lambda found: b"%%%02x" % found[0][0], target)
    if not target.startswith(b"/"):
        if not target.startswith(b"http://"):
            raise Wrong
        found = re.match(rb"http://([^/?]*)", target)
        assert found is not None
        host, target = found[1], target[found.end() :]
    server = HOST.fullmatch(host)
    path, mark, query = target.partition(b"?")
    if server is None or not PATH.fullmatch(path) or not QUERY.fullmatch(query):
        raise Wrong
    message.host = server[1].decode().lower()
    message.port = int(server[2] or 80)
    if not 1 <= message.port <= 65535:
        raise Wrong
    message.path = path.decode()
    try:
        for pair in filter(None, query.replace(b"+", b" ").split(b"&")):
            name, _, value = pair.partition(b"=")
            message.query.append((unquote_to_bytes(name).decode(), unquote_to_bytes(value).decode()))
    except UnicodeDecodeError:
        raise Wrong from None


@dataclass
class Meaning:
    """The requests that a server has to see, and the status of the refusal at the end, or 0.

    `methods` has one more when the body of the last request is wrong.
    """

    requests: list[Message] = field(default_factory=list)
    methods: list[bytes] = field(default_factory=list)
    refusal: int = 0
    # More bytes come after the last request that the server reads.
    has_more: bool = False


def meaning_of(data: bytes) -> Meaning:
    """What a connection with these bytes, and then no more, says to the server of the test."""
    reader = Reader(data)
    found = Meaning()
    while reader.at < len(data):
        try:
            message = read_head(reader)
            words = message.start.split(b" ")
            if len(words) != 3 or not TOKEN.fullmatch(words[0]) or words[2] not in {b"HTTP/1.1", b"HTTP/1.0"}:
                raise Wrong
            is_new = words[2] == b"HTTP/1.1"
            hosts = message.all(b"host")
            if len(hosts) > 1 or is_new and not hosts:
                raise Wrong
            find_length(message)
            if message.length == -1 and not is_new:
                raise Wrong
            read_target(message, words[1], (hosts or [b""])[0] or b"localhost")
        except (Wrong, TooLarge, Cut) as error:
            found.refusal = {Wrong: 400, TooLarge: 431, Cut: 0}[type(error)]
            break
        found.methods.append(message.method)
        if message.path == "/unread":
            found.requests.append(message)
            asks = is_new and message.has(b"expect", b"100-continue") and message.length > 0
            if message.length == -1 or message.length > SHORT or asks:
                break
            reader.at += max(message.length, 0)
        else:
            try:
                message.body = read_chunks(reader) if message.length == -1 else reader.take(max(message.length, 0))
            except (Wrong, TooLarge, Cut):
                found.refusal = 400
                break
            found.requests.append(message)
        if not is_new or message.has(b"connection", b"close"):
            break
    found.has_more = reader.at < len(data)
    return found


@dataclass
class Answer:
    """What a client has to make of an answer: its head and its body, or a reason. `at` is where the answer ends."""

    message: Message | None = None
    status: int = 0
    reason: str = ""
    at: int = 0
    is_whole: bool = False


def answer_of(data: bytes, method: bytes) -> Answer:
    """What these bytes, and then the end of the connection, say to a client."""
    reader = Reader(data)
    found = Answer()
    try:
        while True:
            message = read_head(reader)
            status = re.fullmatch(rb"HTTP/1\.[^ ]* ([1-9][0-9]{2})(?: .*)?", message.start)
            if status is None or status[1] == b"101":
                raise Wrong
            if status[1][:1] != b"1":
                break
        find_length(message)
        found.message, found.status = message, int(status[1])
        if method == b"HEAD" or found.status in {204, 304}:
            message.length = 0
        if message.length == -1:
            message.body = read_chunks(reader)
        elif message.length == -2:
            message.body = reader.take(len(data) - reader.at)
        else:
            message.body = reader.take(message.length)
        found.is_whole = message.length != -2
    except (Wrong, TooLarge, Cut) as error:
        found.reason = {Wrong: "BadMessage", TooLarge: "TooLarge", Cut: "Connection"}[type(error)]
    found.at = reader.at
    return found


# Making messages

ODD = [b"\r", b"\n", b"\r\n", b"\t", b" ", b":", b";", b",", b"\0", b"\x0b", b"\x0c", b"\x7f", b"\xff", b"\xc2\xa0"]
ODD += [b"\xc2\x85", b"\xa0", b"0", b"1", b"-", b"+", b"x", b"#", b"?", b"%", b"/", b"\\", b"@", b"\xe2\x80\x8b"]
SPACES = [b" "] * 30 + [b"", b"  ", b"\t", b" \t ", b"\xc2\xa0", b"\xe2\x80\x83", b"\xc2\x85"]
TARGETS = [b"/", b"/a/b", b"//two", b"/a%2Fb", b"/%c3%a9?x=1&x=2&y", b"/a?q=a+b%20c&&=1", b"/[a]?{b}|^`", b"/unread"]
TARGETS += [b"/caf\xc3\xa9", b"http://other:81/abs?z", b"http://other", b"/../a", b"/unread", b"/unread?x", b"*"]
TARGETS += [b"/a#b", b"/%zz", b"/%", b"/\xff", b"/?q=%ff", b"h:443", b"/a\tb", b"http://u@h/", b"https://h/", b""]
HOSTS = [b"h", b"H.example:8080", b"127.0.0.1:1", b"h:", b""]
BAD_HOSTS = [b"h:0", b"h:65536", b"h/x", b"a@h", b"h h", b"h:8x", b"h\xc3\xa9", b"h,i", b":80", b"%41"]
METHODS = [b"GET", b"POST", b"PUT", b"HEAD", b"X-Y", b"get"]
CODINGS = [b"chunked"] * 8 + [
    b"Chunked",
    b"identity",
    b"gzip, chunked",
    b"chunked, chunked",
    b"xchunked",
    b"",
    b'"chunked"',
]


def mostly(random: Random, usual: list[bytes], others: list[bytes], rate: float = 0.06) -> bytes:
    return random.choice(others if random.random() < rate else usual)


def random_body(random: Random) -> bytes:
    size = random.choice([0, 1, 2, 9, 10, 15, 16, 17, 255, 300, random.randrange(3000)])
    kind = random.random()
    if kind < 0.3:  # Another request, that nobody must take for one
        return b"GET /inside HTTP/1.1\r\nHost: evil\r\n\r\n" * (size % 4)
    return random.randbytes(size) if kind < 0.7 else random.choice([b"\r\n", b"0\r\n\r\n", b"a", b"\n"]) * (size // 2)


def chunked(random: Random, body: bytes) -> bytes:
    found = b""
    at = 0
    while at < len(body):
        size = random.randrange(1, random.choice([3, 20, 4000]))
        piece = body[at : at + size]
        digits = b"%x" % len(piece)
        digits = random.choice([digits, digits.upper(), b"0" * random.randrange(4) + digits])
        extra = mostly(
            random,
            [b"", b"", b";a=b", b';a="x y"'],
            [b" ", b" ;a", b";\xff", b";" + b"a" * 9000, b"g", b"\xc2\xa0"],
            0.005,
        )
        end = mostly(random, [b"\r\n"], [b"\n", b"", b"x\r\n", b"\r\r\n"], 0.004)
        found += digits + extra + b"\r\n" + piece + end
        at += size
    last = mostly(random, [b"0", b"0", b"00", b"0;x"], [b"-0", b"0x0", b"", b" 0"], 0.03)
    trailer = random.choice([b"", b"", b"", b"X-T: 1\r\n", b"Content-Length: 5\r\n"])
    return found + last + b"\r\n" + trailer + b"\r\n"


def random_headers(random: Random) -> list[bytes]:
    lines = []
    for _ in range(random.randrange(4)):
        name = random.choice([b"X-A", b"x-a", b"Accept", b"Cookie", b"!#$%&'*+-.^_`|~9", b"Trailer"])
        value = random.choice(
            [b"", b"a", b"a  b", b"caf\xc3\xa9", b"\xe9", b"a:b;c,d", b'"q\\"', b"x" * random.randrange(300)]
        )
        lines.append(name + b":" + random.choice(SPACES) + value + random.choice(SPACES))
    if random.random() < 0.02:
        lines += [b"X-%d: a" % number for number in range(random.randrange(190, 206))]
    if random.random() < 0.02:
        lines.append(b"X-Long: " + b"y" * random.choice([8100, 8190, 65000, 65400, 65525, 65600, 70000]))
    return lines


def framed(random: Random, body: bytes) -> tuple[list[bytes], bytes]:
    """The headers that tell where the body ends, sometimes wrong ones, and the body as it goes out."""
    kind = random.random()
    space, after = (random.choice(SPACES) if random.random() < 0.2 else b" " for _ in range(2))
    if kind < 0.15 and not body:
        return [], b""
    if kind < 0.55:
        size = b"%d" % len(body)
        length = mostly(
            random,
            [size, size, b"0" + size],
            [b"+" + size, b"-1", size + b", " + size, b"0x1", b"", b"9" * 19, size + b" 1"],
        )
        lines = [random.choice([b"Content-Length", b"content-length"]) + b":" + space + length + after]
        sent = body
    else:
        lines = [b"Transfer-Encoding:" + space + mostly(random, [b"chunked", b"Chunked"], CODINGS) + after]
        sent = chunked(random, body)
    if random.random() < 0.06:
        lines.append(
            random.choice(
                [lines[0], b"Content-Length: 3", b"Transfer-Encoding: chunked", b"Transfer-Encoding: identity"]
            )
        )
    if random.random() < 0.04:
        lines[0] = random.choice([lines[0].replace(b":", b" :", 1), b" " + lines[0], lines[0].replace(b"-", b"_", 1)])
    return lines, sent


def random_request(random: Random) -> bytes:
    lines = random_headers(random)
    if random.random() < 0.97:
        lines.append(b"Host:" + random.choice(SPACES[:33]) + mostly(random, HOSTS, BAD_HOSTS))
    more, sent = framed(random, random_body(random))
    lines += more
    if random.random() < 0.1:
        lines.append(b"Expect: " + random.choice([b"100-continue", b"100-Continue", b"x"]))
    if random.random() < 0.1:
        lines.append(b"Connection: " + random.choice([b"close", b"keep-alive", b"a, Close ", b"closed"]))
    random.shuffle(lines)
    version = mostly(
        random,
        [b"HTTP/1.1"] * 9 + [b"HTTP/1.0"],
        [b"HTTP/1.2", b"http/1.1", b"HTTP/11", b"HTTP/2.0", b"HTTP/1.1 "],
        0.03,
    )
    target = mostly(random, TARGETS[:14], TARGETS, 0.15)
    start = random.choice(METHODS) + b" " + target + b" " + version
    before = random.choice([b""] * 9 + [b"\r\n"])
    return before + b"\r\n".join([start, *lines, b"", b""]) + sent


def random_answer(random: Random) -> bytes:
    before = b"HTTP/1.1 100 Continue\r\n\r\n" * random.choice([0, 0, 0, 0, 1, 2])
    more, sent = framed(random, random_body(random))
    lines = random_headers(random) + more
    if random.random() < 0.1:
        lines.append(b"Connection: " + random.choice([b"close", b"keep-alive"]))
    random.shuffle(lines)
    status = mostly(
        random,
        [b"200", b"200", b"404", b"301", b"204", b"304", b"500"],
        [b"101", b"99", b"0200", b"2x0", b"", b"-20", b"103"],
    )
    start = mostly(
        random, [b"HTTP/1.1 ", b"HTTP/1.1 ", b"HTTP/1.0 "], [b"HTTP/2 ", b"HTTP/1.1", b"ICY ", b"HTTP/1.1  "], 0.03
    )
    start += status + random.choice([b" OK", b" ", b"", b" Not \xc3\xa9 ok"])
    return before + b"\r\n".join([start, *lines, b"", b""]) + sent


def mutated(random: Random, data: bytes) -> bytes:
    """The same with a few small changes, near a line end more often than elsewhere."""
    for _ in range(random.choice([0, 0, 0, 1, 1, 2, 3])):
        places = [found.start() for found in re.finditer(rb"[\r\n:]", data)] or [0]
        at = random.choice(places) if random.random() < 0.6 else random.randrange(len(data) + 1)
        until = at + random.choice([0, 0, 1, 1, 2])
        kind = random.random()
        if kind < 0.75:
            data = data[:at] + random.choice([b"", *ODD]) + data[until:]
        elif kind < 0.9:
            data = data[:at] + data[at : at + random.randrange(30)] + data[at:]
        else:
            data = data[:at]
    return data


def pieces_of(random: Random, data: bytes) -> list[bytes]:
    cuts = sorted(random.randrange(len(data) + 1) for _ in range(random.choice([0, 0, 1, 2, 5])))
    return [data[start:end] for start, end in zip([0, *cuts], [*cuts, len(data)], strict=True) if end > start]
