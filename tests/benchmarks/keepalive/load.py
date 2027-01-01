"""The client of the keep-alive workload: the request mixes of server.sl, the answers, and a closed loop that checks them.

Each connection has one request on the way. The requests of a run are taken in turns from the cycle of the mix, so the
mix is the same whichever connection is fast. Only the standard library of Python.
"""

from __future__ import annotations

import json
import re
import selectors
import socket
import time
from collections import Counter
from dataclasses import dataclass, field

TIMEOUT_SECONDS = 30
TEXT = "text/plain; charset=utf-8"
DATE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d\d (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4} \d\d:\d\d:\d\d GMT"
)


@dataclass(frozen=True)
class Exchange:
    """A request and the whole answer that it must get, apart from the value of `date`."""

    method: str
    target: str
    request: bytes
    status: int
    content_type: str
    body: bytes


def exchange(method: str, target: str, status: int, content_type: str, body: bytes, sent: bytes = b"") -> Exchange:
    head = f"{method} {target} HTTP/1.1\r\nHost: localhost\r\n"
    if method == "POST":
        head += f"Content-Type: application/json\r\nContent-Length: {len(sent)}\r\n"
    return Exchange(method, target, f"{head}\r\n".encode() + sent, status, content_type, body)


def compact(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()


def user(number: int) -> dict[str, object]:
    return {"id": number, "name": f'Ana "{number}" é\n', "admin": number % 2 == 0}


def _mix(*parts: tuple[int, Exchange]) -> list[Exchange]:
    """A cycle that has each exchange as often as its weight, spread over the cycle."""
    places = [((turn + 0.5) / weight, number) for number, (weight, _) in enumerate(parts) for turn in range(weight)]
    return [parts[number][1] for _, number in sorted(places)]


def _mixes() -> dict[str, list[Exchange]]:
    echoed = compact({"note": "x" * 500})
    posted = compact(user(7))
    return {
        "http": _mix(
            (8, exchange("GET", "/plain", 200, TEXT, b"Hello, world!\n")),
            (1, exchange("GET", "/large", 200, TEXT, b"0123456789abcdef" * 1024)),
            (1, exchange("POST", "/echo", 200, "application/octet-stream", echoed, echoed)),
        ),
        "routing": _mix(
            (4, exchange("GET", "/health", 200, TEXT, b"ok")),
            (3, exchange("GET", "/users/42", 200, TEXT, b"user 42")),
            (2, exchange("GET", "/users/7/posts/9", 200, TEXT, b"user 7 post 9")),
            (1, exchange("GET", "/nowhere", 404, TEXT, b"not found")),
        ),
        "json": _mix(
            (6, exchange("GET", "/users/1", 200, "application/json", compact(user(1)))),
            (2, exchange("GET", "/users", 200, "application/json", compact([user(n) for n in range(50)]))),
            (2, exchange("POST", "/users", 201, "application/json", posted, posted)),
        ),
    }


MIXES = _mixes()


def answer_length(data: bytes) -> int | None:
    """The bytes of the first answer in `data`, or None while it is not all there."""
    end = data.find(b"\r\n\r\n")
    if end < 0:
        return None
    found = re.search(rb"\r\ncontent-length: *(\d+)\r\n", data[: end + 2], re.IGNORECASE)
    length = end + 4 + (int(found[1]) if found else 0)
    return length if len(data) >= length else None


def problem(answer: bytes, wanted: Exchange) -> str | None:
    """What is wrong with an answer, or None. It has to leave the connection open."""
    head, _, body = answer.partition(b"\r\n\r\n")
    first, *lines = head.decode("latin-1").split("\r\n")
    words = first.split(" ")
    if len(words) < 2 or words[0] != "HTTP/1.1" or words[1] != str(wanted.status):
        return f"status line {first!r}, not {wanted.status}"
    headers: dict[str, list[str]] = {}
    for line in lines:
        name, _, value = line.partition(":")
        headers.setdefault(name.lower(), []).append(value.strip())
    for name, value in (("content-type", wanted.content_type), ("content-length", str(len(wanted.body)))):
        if headers.get(name) != [value]:
            return f"{name} {headers.get(name)}, not {value!r}"
    date = headers.get("date", [])
    if len(date) != 1 or not DATE.fullmatch(date[0]):
        return f"date {date}"
    if "connection" in headers or "transfer-encoding" in headers:
        return "the server closes the connection or sends chunks"
    if body != wanted.body:
        return f"body of {len(body)} bytes that is not the expected one: {body[:80]!r}"
    return None


@dataclass
class Result:
    requests: int = 0
    errors: int = 0
    # The nanoseconds of each successful request
    latencies: list[int] = field(default_factory=list)
    problems: Counter[str] = field(default_factory=Counter)
    reconnects: int = 0
    seconds: float = 0.0


@dataclass
class _Connection:
    socket: socket.socket
    wanted: Exchange | None = None
    data: bytes = b""
    started: int = 0


class Client:
    """A fixed number of keep-alive connections to a server on 127.0.0.1."""

    def __init__(self, port: int, connections: int, mix: list[Exchange]) -> None:
        self._port = port
        self._mix = mix
        self._selector = selectors.DefaultSelector()
        self._sent = 0
        self._connections = [self._connect() for _ in range(connections)]

    def _connect(self) -> _Connection:
        stream = socket.create_connection(("127.0.0.1", self._port), timeout=TIMEOUT_SECONDS)
        stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        connection = _Connection(stream)
        self._selector.register(stream, selectors.EVENT_READ, connection)
        return connection

    def _send(self, connection: _Connection) -> None:
        connection.wanted = self._mix[self._sent % len(self._mix)]
        self._sent += 1
        connection.data = b""
        connection.started = time.perf_counter_ns()
        try:
            connection.socket.sendall(connection.wanted.request)
        except OSError:
            pass  # The read of this connection reports it.

    def _drop(self, connection: _Connection) -> None:
        self._selector.unregister(connection.socket)
        connection.socket.close()
        self._connections.remove(connection)

    def run(self, requests: int) -> Result:
        """Send `requests` requests and check each answer. A failed one gets a new connection, and is not sent again."""
        result = Result()
        left = requests
        started = time.perf_counter()
        for connection in self._connections:
            if left:
                left -= 1
                self._send(connection)
        while result.requests < requests:
            ready = self._selector.select(TIMEOUT_SECONDS)
            done = [(key.data, self._read(key.data)) for key, _ in ready]
            if not ready:
                done = [(each, "no answer in time") for each in self._connections if each.wanted is not None]
            for connection, found in done:
                if found is None:
                    continue  # Not all of the answer is here.
                result.requests += 1
                connection.wanted = None
                if found:
                    result.errors += 1
                    result.problems[found] += 1
                    result.reconnects += 1
                    self._drop(connection)
                    connection = self._connect()
                    self._connections.append(connection)
                else:
                    result.latencies.append(time.perf_counter_ns() - connection.started)
                if left:
                    left -= 1
                    self._send(connection)
        result.seconds = time.perf_counter() - started
        return result

    def _read(self, connection: _Connection) -> str | None:
        """Take what came. None: wait for more. An empty text: a good answer. Else, what is wrong."""
        try:
            piece = connection.socket.recv(65536)
        except OSError as error:
            return f"read: {type(error).__name__}"
        if not piece or connection.wanted is None:
            return "the server closed the connection" if not piece else "bytes after the answer"
        connection.data += piece
        length = answer_length(connection.data)
        if length is None:
            return None
        if length != len(connection.data):
            return "bytes after the answer"
        return problem(connection.data, connection.wanted) or ""

    def close(self) -> None:
        for connection in list(self._connections):
            self._drop(connection)
        self._selector.close()
