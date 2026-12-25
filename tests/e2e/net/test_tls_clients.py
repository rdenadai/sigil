"""`net.connect` with `tls=true` against servers of Python, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21l-tls.sl.
"""

import hashlib
import socket
import ssl
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary
from tests.e2e.net.certificates import Authority, server_context
from tests.e2e.net.servers import DOUBLED, Handler, Server, check, echo, receive_all, reset, serve

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Tries the host, the port and the file of trust of its arguments, and says how that ended.
CLIENT = """import std.env as env
import std.net as net

async fn main() -> None:
    let host = env.args().get(0)
    let port = int32(env.args().get(1))
    match await net.connect(host, port, tls=true, trust=env.args().get(2)):
        Ok(_) => print('connected')
        Err(e) => print(`{e.reason} {e.message}`)
"""


@pytest.fixture(scope="module")
def clients(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return binaries(tmp_path_factory.mktemp("client"), CLIENT)


def attempt(clients: list[Path], server: Server, host: str, trust: Path | str) -> str:
    """What both builds of the client say, without the port."""
    said = [run_asan_binary(client, host, str(server.port), str(trust)) for client in clients]
    assert [(result.returncode, result.stderr) for result in said] == [(0, "")] * 2, said
    assert said[0].stdout == said[1].stdout
    return said[0].stdout.replace(f" port {server.port}:", "").rstrip("\n")


@pytest.fixture(scope="module")
def authority(tmp_path_factory: pytest.TempPathFactory) -> Authority:
    authority = Authority(tmp_path_factory.mktemp("authority"))
    authority.issue("good", "DNS:localhost,DNS:*.wild.test,IP:127.0.0.1")
    return authority


def good(authority: Authority) -> tuple[Path, Path]:
    return authority.folder / "good.pem", authority.folder / "good.key"


def secure(context: ssl.SSLContext, handler: Callable[[ssl.SSLSocket], object]) -> Handler:
    """Greet as a server with TLS, then handle the connection. A greeting that fails gives the name of its error."""

    def handle(connection: socket.socket) -> object:
        try:
            greeted = context.wrap_socket(connection, server_side=True)
        except ssl.SSLError as error:
            return error.reason
        except OSError as error:
            return type(error).__name__
        try:
            with greeted:
                return handler(greeted)
        except (BrokenPipeError, ConnectionResetError):
            return None  # The program ended first.

    return handle


def speaks_http(connection: socket.socket) -> None:
    connection.recv(100)
    connection.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")


def goodbye(connection: ssl.SSLSocket) -> None:
    connection.unwrap()


def main(authority: Authority, *lines: str, before: str = "") -> str:
    """A program that has a connection `s` to the server."""
    body = "".join(f"    {line}\n" for line in lines)
    return (
        f"{before}async fn main() -> Result[None, NetError]:\n"
        f"    let s = try await net.connect('localhost', PORT, tls=true, trust='{authority.trust}')\n{body}"
        "    return Ok(None)\n"
    )


UNKNOWN = "TlsFailed connect 'localhost' the certificate of 'localhost' comes from nobody that this program trusts"


def test_the_certificate_must_fit(tmp_path: Path, authority: Authority, clients: list[Path]) -> None:
    # What each server shows, the host that the program asks for, and what is wrong with the certificate.
    cases = [
        (good(authority), "localhost", ""),
        (good(authority), "127.0.0.1", ""),
        (authority.issue("case", "DNS:LocalHost"), "localhost.", ""),
        (authority.issue("name", "DNS:example.com"), "localhost", "is for another name"),
        (authority.issue("name-only", "DNS:localhost"), "127.0.0.1", "is for another name"),
        # The subject names the host, which only old programs accept.
        (authority.issue("localhost", "DNS:example.com"), "localhost", "is for another name"),
        (authority.issue("old", "DNS:localhost", end="20261130120000Z"), "localhost", "ended on 2026-11-30"),
        (authority.issue("early", "DNS:localhost", start="20890101000000Z"), "localhost", "starts on 2089-01-01"),
        (
            Authority(tmp_path / "other").issue("unknown", "DNS:localhost"),
            "localhost",
            "comes from nobody that this program trusts",
        ),
    ]
    for files, host, wrong in cases:
        expected = f"TlsFailed connect '{host}' the certificate of '{host}' {wrong}" if wrong else "connected"
        with serve(secure(server_context(files), receive_all)) as server:
            assert attempt(clients, server, host, authority.trust) == expected


def test_who_is_trusted(authority: Authority, clients: list[Path], monkeypatch: pytest.MonkeyPatch) -> None:
    with serve(secure(server_context(good(authority)), receive_all)) as server:
        # The file can name one server, and not who signed its certificate.
        assert attempt(clients, server, "localhost", good(authority)[0]) == "connected"
        assert attempt(clients, server, "localhost", authority.issue("sibling", "DNS:localhost")[0]) == UNKNOWN
        # Without a file, the system decides.
        assert attempt(clients, server, "localhost", "") == UNKNOWN
        monkeypatch.setenv("SSL_CERT_FILE", str(authority.trust))
        assert attempt(clients, server, "localhost", "") == "connected"


def test_files_that_name_nobody(tmp_path: Path, authority: Authority, clients: list[Path]) -> None:
    empty = tmp_path / "empty.pem"
    empty.touch()
    missing = tmp_path / "missing.pem"
    with serve(receive_all) as server:
        for path, reason in (
            (missing, "no such file or directory"),
            (empty, "it has no certificate in PEM form"),
            (good(authority)[1], "it has no certificate in PEM form"),
        ):
            said = attempt(clients, server, "localhost", path)
            assert said == f"TlsFailed connect 'localhost' cannot use '{path}': {reason}"
        assert server.take_results() == []


def test_arguments_that_do_not_fit(tmp_path: Path) -> None:
    source = (
        "async fn attempt(tls: bool, trust: string) -> None:\n"
        "    match await net.connect('localhost', PORT, tls=tls, trust=trust):\n"
        "        Ok(_) => print('connected')\n"
        "        Err(e) => print(`{e.reason} {e.message.replace('port PORT: ', '')}`)\n\n"
        "async fn main() -> None:\n"
        "    await attempt(true, 'a\\0b')\n    await attempt(false, 'ca.pem')\n"
        # The values decide, so this one has no TLS.
        "    await attempt(false, '')\n"
        # Parameters that are not given are empty.
        "    match await net.connect('localhost', PORT, tls=true):\n"
        "        Ok(_) => print('connected')\n        Err(e) => print(e.message)\n"
        "    match await net.listen('127.0.0.1', 0, certificate='cert.pem'):\n"
        "        Ok(_) => print('listens')\n        Err(e) => print(e.message)\n"
    )
    expected = (
        "InvalidArgument connect 'localhost' the name of a file must not have NUL characters\n"
        "InvalidArgument connect 'localhost' trust needs tls=true\nconnected\n"
        "connect 'localhost' port PORT: TLS failed: the other side does not speak TLS\n"
        "listen '127.0.0.1' port 0: certificate and key go together\n"
    )
    with serve(speaks_http) as server:
        check(tmp_path, server, source, expected.replace("PORT", str(server.port)))


def test_data_goes_both_ways(tmp_path: Path, authority: Authority) -> None:
    size = 2**21
    source = main(
        authority,
        f"let sent = doubled('0123456789abcdef', {21 - 4})",
        "let writing = spawn(net.write(s, sent))",
        "let count: int64 = 0",
        "loop:",
        "    if count == len(sent):",
        "        break",
        "    let data = (try await net.read(s, 100000)) ?? []",
        "    count += len(data)",
        "    for at in 0..len(data):",
        "        if data.get(at) != sent.get(count - len(data) + at):",
        "            print('wrong')",
        "try await writing",
        "print(count)",
        # Fewer bytes than one record has.
        "try await net.write(s, encoding.utf8('one two'))",
        "print(`{shown(await net.read(s, 3))}{shown(await net.read(s, 1))}{shown(await net.read(s, 9))}`)",
        "print(shown(await net.read(s, 0)))",
        "try await net.write(s, [])",
        "try await net.close(s)",
        "print(`{shown(await net.read(s, 1))} {word(await net.write(s, []))}`)",
        before=DOUBLED,
    )
    with serve(secure(server_context(good(authority)), echo)) as server:
        check(tmp_path, server, source, f"{size}\n'one'' ''two'\n''\nClosed Closed\n")


@pytest.mark.parametrize("version", [ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3])
def test_the_name_is_sent_and_the_end_is_said(tmp_path: Path, authority: Authority, version: ssl.TLSVersion) -> None:
    context = server_context(good(authority))
    context.minimum_version = context.maximum_version = version
    names: list[object] = []
    context.sni_callback = lambda connection, name, _: names.append(name)

    def handle(connection: ssl.SSLSocket) -> object:
        # recv gives b"" for a goodbye, and an error for a connection that was cut.
        received = connection.recv(100) + connection.recv(100)
        return received, connection.version(), names.pop()

    source = main(authority, "try await net.write(s, encoding.utf8('last words'))", "try await net.close(s)")
    with serve(secure(context, handle)) as server:
        check(tmp_path, server, source, "", results=[(b"last words", version.name.replace("_", "."), "localhost")])


def test_servers_that_do_not_greet(authority: Authority, clients: list[Path]) -> None:
    def ends_the_greeting(connection: socket.socket) -> None:
        connection.recv(65536)

    def says_half(connection: socket.socket) -> None:
        connection.recv(65536)
        # The head of a record of the greeting with 100 bytes, of which 10 come.
        connection.sendall(b"\x16\x03\x03\x00\x64" + bytes([2, 0, 0, 96, 3, 3, 0, 0, 0, 0]))

    def resets(connection: socket.socket) -> None:
        connection.recv(65536)
        reset(connection)

    failed = "TlsFailed connect 'localhost' TLS failed: "
    for handler, expected in (
        (speaks_http, f"{failed}the other side does not speak TLS"),
        (ends_the_greeting, f"{failed}the other side ended the greeting"),
        (says_half, f"{failed}the other side ended the greeting"),
        (resets, "ConnectionReset connect 'localhost' connection reset by peer"),
    ):
        with serve(handler) as server:
            assert attempt(clients, server, "localhost", authority.trust) == expected


def test_a_cut_connection_is_not_the_end_of_the_data(tmp_path: Path, authority: Authority) -> None:
    def cut(connection: ssl.SSLSocket) -> None:
        connection.sendall(b"half")
        connection.recv(1)
        connection.shutdown(socket.SHUT_RDWR)

    reading = (
        "print(shown(await net.read(s, 9)))",
        "try await net.write(s, encoding.utf8('.'))",
        "for _ in 0..2:",
        "    match await net.read(s, 9):",
        "        Ok(data) => print(content(data))",
        "        Err(e) => print(`{e.reason} {e.message}`)",
        "print(word(await net.close(s)))",
    )
    reason = "TlsFailed read: the connection was cut: it ended without the goodbye of TLS\n"
    (tmp_path / "cut").mkdir()
    with serve(secure(server_context(good(authority)), cut)) as server:
        check(tmp_path / "cut", server, main(authority, *reading), f"'half'\n{reason}{reason}ok\n")

    def polite(connection: ssl.SSLSocket) -> None:
        connection.sendall(b"all")
        connection.recv(1)
        connection.unwrap()

    (tmp_path / "polite").mkdir()
    with serve(secure(server_context(good(authority)), polite)) as server:
        check(tmp_path / "polite", server, main(authority, *reading), "'all'\nEOF\nEOF\nok\n")


def test_a_client_that_only_writes_loses_nothing(tmp_path: Path, authority: Authority) -> None:
    def slow(connection: ssl.SSLSocket) -> bytes:
        # The tickets of the greeting wait at the client, which closes long before this reads.
        time.sleep(0.4)
        received = receive_all(connection)
        if received == b"stay":
            # Never ends its side. The client does not wait for ever.
            time.sleep(3)
        return received

    lines = [
        line
        for text in ("last words", "stay")
        for line in (
            f"let {text[:4]} = try await net.connect('localhost', PORT, tls=true, trust='{authority.trust}')",
            f"try await net.write({text[:4]}, encoding.utf8('{text}'))",
            f"try await net.close({text[:4]})",
        )
    ]
    with serve(secure(server_context(good(authority)), slow)) as server:
        source = main(authority, *lines, "try await net.close(s)")
        check(tmp_path, server, source, "", results=[b"", b"last words", b"stay"])


def test_wrong_bytes_break_the_connection(tmp_path: Path, authority: Authority) -> None:
    def handle(connection: ssl.SSLSocket) -> None:
        connection.sendall(b"good")
        connection.recv(1)
        plain = socket.socket(fileno=connection.detach())
        with plain:
            # A record that nobody with the keys made.
            plain.sendall(b"\x17\x03\x03\x00\x20" + bytes(32))
            plain.settimeout(20)
            receive_all(plain)

    source = main(
        authority,
        "print(shown(await net.read(s, 9)))",
        "try await net.write(s, encoding.utf8('.'))",
        "let first = spawn(net.read(s, 9))",
        "let second = spawn(net.read(s, 9))",
        "print(shown(await first))",
        "print(shown(await second))",
        "print(word(await net.write(s, encoding.utf8('x'))))",
        "print(word(await net.close(s)))",
    )
    with serve(secure(server_context(good(authority)), handle)) as server:
        check(tmp_path, server, source, "'good'\n" + "TlsFailed\n" * 3 + "ok\n")


def test_cancel_at_each_step(tmp_path: Path, authority: Authority) -> None:
    def silent(connection: socket.socket) -> bool:
        """Never greet. The program closes the connection."""
        received = receive_all(connection)
        return received[:1] == b"\x16"

    source = (
        "import std.time as time\n\n"
        f"async fn give_up(ms: int64) -> None:\n"
        f"    let connecting = spawn(net.connect('localhost', PORT, tls=true, trust='{authority.trust}'))\n"
        "    await pause(ms)\n"
        "    cancel(connecting)\n\n"
        "async fn main() -> None:\n"
        "    for ms in [0, 0, 1, 2, 5, 300]:\n        await give_up(ms)\n"
        "    await pause(100)\n"
        "    print('done')\n"
    )
    with serve(silent) as server:
        check(tmp_path, server, source, "done\n")


def test_a_cancelled_write_and_a_stream_that_is_dropped(tmp_path: Path, authority: Authority) -> None:
    def handle(connection: ssl.SSLSocket) -> object:
        time.sleep(0.3)
        try:
            while connection.recv(65536):
                pass
        except OSError as error:
            return "cut" if isinstance(error, (ssl.SSLEOFError, ConnectionResetError)) else repr(error)
        return "goodbye"

    source = main(
        authority,
        "let writing = spawn(net.write(s, doubled('0', 24)))",
        "await pause(50)",
        "cancel(writing)",
        before=DOUBLED,
    )
    with serve(secure(server_context(good(authority)), handle), receive_buffer=4096) as server:
        # The data is not complete, and the server can tell.
        check(tmp_path, server, source, "", results=["cut"])


def test_the_last_task_of_a_stream_without_a_name(tmp_path: Path, authority: Authority) -> None:
    def handle(connection: ssl.SSLSocket) -> None:
        connection.sendall(connection.recv(10) * 2)
        goodbye(connection)

    source = (
        "async fn start() -> Result[list[Task[Result[Option[list[byte]], NetError]]], NetError]:\n"
        f"    let s = try await net.connect('localhost', PORT, trust='{authority.trust}', tls=true)\n"
        "    let _ = spawn(net.write(s, encoding.utf8('ab')))\n"
        "    return Ok([spawn(net.read(s, 2)), spawn(net.read(s, 2))])\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    for task in try await start():\n        print(shown(await task))\n    return Ok(None)\n"
    )
    with serve(secure(server_context(good(authority)), handle)) as server:
        check(tmp_path, server, source, "'ab'\n'ab'\n")


def test_the_function_as_a_value_has_tls(tmp_path: Path, authority: Authority) -> None:
    source = (
        "async fn use(connect: Callable[string, int32, bool, string, Task[Result[TcpStream, NetError]]])"
        " -> Result[None, NetError]:\n"
        f"    let s = try await connect('localhost', PORT, true, '{authority.trust}')\n"
        "    print(shown(await net.read(s, 9)))\n    return Ok(None)\n\n"
        "async fn main() -> Result[None, NetError]:\n    return await use(net.connect)\n"
    )
    with serve(secure(server_context(good(authority)), lambda c: c.sendall(b"hello"))) as server:
        check(tmp_path, server, source, "'hello'\n")


def test_no_two_connections_share_their_state(tmp_path: Path, authority: Authority) -> None:
    def digest(connection: ssl.SSLSocket) -> None:
        received = b""
        while len(received) < 100_000:
            received += connection.recv(65536)
        connection.sendall(hashlib.sha256(received).hexdigest().encode())
        goodbye(connection)

    expected = "".join(f"{hashlib.sha256(str(n).encode() * 100_000).hexdigest()}\n" for n in range(5))
    source = (
        "async fn talk(n: int32) -> Result[string, NetError]:\n"
        f"    let s = try await net.connect('localhost', PORT, tls=true, trust='{authority.trust}')\n"
        "    let data: list[byte] = []\n"
        "    for _ in 0..100000:\n        data.append(byte(48 + n))\n"
        "    try await net.write(s, data)\n"
        "    let answer = (try await net.read(s, 100)) ?? []\n"
        "    assert (try await net.read(s, 1)) is None\n"
        "    try await net.close(s)\n    return Ok(encoding.from_utf8_lossy(answer))\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    let tasks: list[Task[Result[string, NetError]]] = []\n"
        "    for n in 0..5:\n        tasks.append(spawn(talk(n)))\n"
        "    for task in tasks:\n        print(try await task)\n"
        "    return Ok(None)\n"
    )
    with serve(secure(server_context(good(authority)), digest)) as server:
        check(tmp_path, server, source, expected)
