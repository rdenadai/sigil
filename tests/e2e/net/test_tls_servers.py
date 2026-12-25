"""`net.listen` with a certificate, against clients of Sigil, Python and OpenSSL, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21l-tls.sl.
"""

import os
import pty
import socket
import ssl
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP, HANG_SECONDS, binaries, run_with_asan
from tests.e2e.net.certificates import Authority
from tests.e2e.net.servers import DOUBLED, IMPORTS, receive_all, reset

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# The server says its port, serves each client in a Task, and stops after the client that sends 'stop'.
SERVER = (
    IMPORTS
    + """from std.network.net import TcpListener

async fn answer(client: TcpStream, server: TcpListener) -> Result[None, NetError]:
    let said = ''
    loop:
        let data = try await net.read(client, 4096)
        if data is None:
            break
        let text = encoding.from_utf8_lossy(data ?? [])
        said := `{said}{text}`
        try await net.write(client, encoding.utf8(`<{text}>`))
    try await net.close(client)
    if said == 'stop':
        net.stop(server)
    return Ok(None)

async fn serve(client: TcpStream, server: TcpListener) -> None:
    match await answer(client, server):
        Ok(_) => print('served')
        Err(e) => print(`{e.reason} {e.message}`)

async fn take(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(serve(try await net.accept(server), server))

async fn main() -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', 0, certificate='CERTIFICATE', key='KEY')
    print(net.port(server))
    let _ = await take(server)
    return Ok(None)
"""
)


@pytest.fixture(scope="module")
def authority(tmp_path_factory: pytest.TempPathFactory) -> Authority:
    authority = Authority(tmp_path_factory.mktemp("authority"))
    authority.issue("good", "DNS:localhost,IP:127.0.0.1")
    return authority


def with_files(source: str, authority: Authority) -> str:
    files = {
        "CERTIFICATE": authority.folder / "good.pem",
        "KEY": authority.folder / "good.key",
        "TRUST": authority.trust,
    }
    for word, path in files.items():
        source = source.replace(word, str(path))
    return source


@pytest.fixture(scope="module")
def servers(tmp_path_factory: pytest.TempPathFactory, authority: Authority) -> list[Path]:
    return binaries(tmp_path_factory.mktemp("server"), with_files(SERVER, authority))


class Running:
    """A server in Sigil that runs."""

    def __init__(self, output: TextIO, authority: Authority) -> None:
        self.output = output
        self.port = int(self.says())
        self.context = ssl.create_default_context(cafile=str(authority.trust))

    def plain(self) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), timeout=HANG_SECONDS)

    def client(self, context: ssl.SSLContext | None = None) -> ssl.SSLSocket:
        return (context or self.context).wrap_socket(self.plain(), server_hostname="localhost")

    def says(self) -> str:
        return self.output.readline().rstrip("\n")


@contextmanager
def running(binary: Path, authority: Authority) -> Iterator[Running]:
    """Run the server until a client has stopped it, and expect a clean end."""
    environment = {**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS}
    # A program sends each line to a terminal at once, and keeps those for a pipe.
    screen, terminal = pty.openpty()
    with (
        open(screen, encoding="utf-8") as output,
        subprocess.Popen([str(binary)], env=environment, text=True, stdout=terminal, stderr=subprocess.PIPE) as program,
    ):
        os.close(terminal)
        try:
            server = Running(output, authority)
            yield server
            assert exchange(server.client(), b"stop") == b"<stop>"
            assert server.says() == "served"
            _, errors = program.communicate(timeout=HANG_SECONDS)
            assert (program.returncode, errors) == (0, "")
        finally:
            program.kill()


def exchange(client: ssl.SSLSocket, data: bytes) -> bytes:
    """Send the data, read the answer, and end as TLS asks for."""
    with client:
        client.sendall(data)
        answer = b""
        while len(answer) < len(data) + 2:
            answer += client.recv(100)
        client.unwrap().close()
        return answer


def test_clients_of_python_and_openssl(servers: list[Path], authority: Authority) -> None:
    for binary in servers:
        with running(binary, authority) as server:
            for version in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
                context = ssl.create_default_context(cafile=str(authority.trust))
                context.minimum_version = context.maximum_version = version
                assert exchange(server.client(context), b"hello") == b"<hello>"
                assert server.says() == "served"
            command = ["openssl", "s_client", "-connect", f"127.0.0.1:{server.port}", "-CAfile", str(authority.trust)]
            command += ["-verify_return_error", "-verify_hostname", "localhost", "-quiet", "-no_ign_eof"]
            with subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            ) as client:
                assert client.stdin is not None and client.stdout is not None
                client.stdin.write(b"from openssl")
                client.stdin.flush()
                assert client.stdout.read(14) == b"<from openssl>"
                client.stdin.close()
                assert client.wait(timeout=HANG_SECONDS) == 0
            assert server.says() == "served"


def test_a_client_that_fails_fails_alone(servers: list[Path], authority: Authority) -> None:
    for binary in servers:
        with running(binary, authority) as server:
            # Neither the one that says nothing nor the one that stops in the middle holds the others.
            silent, half = server.plain(), server.plain()
            half.sendall(b"\x16\x03\x01\x00\x64\x01\x00")
            assert exchange(server.client(), b"hello") == b"<hello>"
            assert server.says() == "served"
            silent.close()
            assert server.says() == "TlsFailed read: TLS failed: the other side ended the greeting"
            reset(half)
            assert server.says() == "ConnectionReset read: connection reset by peer"
            with server.plain() as plain:
                plain.sendall(b"GET / HTTP/1.1\r\n\r\n")
                receive_all(plain)
            assert server.says() == "TlsFailed read: TLS failed: the other side does not speak TLS"
            with pytest.raises(ssl.SSLCertVerificationError):
                server.client(ssl.create_default_context(cafile=str(authority.issue("x", "DNS:x")[0])))
            assert server.says().startswith("TlsFailed read: TLS failed: ")
            old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            old.load_verify_locations(authority.trust)
            old.set_ciphers("ALL:@SECLEVEL=0")
            old.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
            old.maximum_version = ssl.TLSVersion.TLSv1_1
            with pytest.raises((ssl.SSLError, ConnectionError)):
                server.client(old)
            assert server.says().startswith("TlsFailed read: TLS failed: ")
            # It ends without the goodbye of TLS.
            cut = server.client()
            cut.sendall(b"stop")
            assert cut.recv(6) == b"<stop>"
            cut.shutdown(socket.SHUT_RDWR)
            cut.close()
            assert server.says() == "TlsFailed read: the connection was cut: it ended without the goodbye of TLS"


def test_the_files_of_a_server(tmp_path: Path, authority: Authority) -> None:
    folder = authority.folder  # Two paths of it are longer than the message of any other error.
    authority.issue("second", "DNS:localhost")
    locked = folder / "locked.key"
    subprocess.run(
        ["openssl", "pkey", "-in", "good.key", "-aes256", "-passout", "pass:word", "-out", locked.name],
        cwd=folder, check=True, timeout=HANG_SECONDS,
    )  # fmt: skip
    source = IMPORTS + with_files(
        f"""async fn attempt(certificate: string, key: string) -> None:
    match await net.listen('127.0.0.1', 0, certificate=certificate, key=key):
        Ok(_) => print('listens')
        Err(e) => print(`{{e.reason}} {{e.message.replace('{folder}/', '')}}`)

async fn main() -> None:
    await attempt('CERTIFICATE', 'KEY')
    await attempt('CERTIFICATE', '')
    await attempt('', 'KEY')
    await attempt('', '')
    await attempt('{folder}/none.pem', 'KEY')
    await attempt('CERTIFICATE', '{folder}/none.key')
    await attempt('KEY', 'KEY')
    await attempt('CERTIFICATE', 'CERTIFICATE')
    await attempt('CERTIFICATE', '{folder}/second.key')
    await attempt('CERTIFICATE', '{locked}')
""",
        authority,
    )
    expected = """listens
InvalidArgument listen '127.0.0.1' port 0: certificate and key go together
InvalidArgument listen '127.0.0.1' port 0: certificate and key go together
listens
TlsFailed listen '127.0.0.1' port 0: cannot use 'none.pem': no such file or directory
TlsFailed listen '127.0.0.1' port 0: cannot use 'none.key': no such file or directory
TlsFailed listen '127.0.0.1' port 0: cannot use 'good.key': it has no certificate in PEM form
TlsFailed listen '127.0.0.1' port 0: cannot use 'good.pem': it has no private key in PEM form
TlsFailed listen '127.0.0.1' port 0: the key in 'second.key' is not for the certificate in 'good.pem'
TlsFailed listen '127.0.0.1' port 0: cannot use 'locked.key': a password protects it
"""
    run_with_asan(tmp_path, source, expected)


PAIR = """
from std.network.net import TcpListener

async fn call(server: TcpListener) -> Result[TcpStream, NetError]:
    return await net.connect('localhost', net.port(server), tls=true, trust='TRUST')

async fn open() -> Result[TcpListener, NetError]:
    return await net.listen('127.0.0.1', 0, certificate='CERTIFICATE', key='KEY')

"""


def test_a_server_that_writes_first_and_closes(tmp_path: Path, authority: Authority) -> None:
    source = IMPORTS + with_files(
        PAIR
        + DOUBLED
        + """async fn give(server: TcpListener, data: list[byte]) -> Result[None, NetError]:
    let client = try await net.accept(server)
    # The writes wait for the greeting, and the close for the writes.
    let first = spawn(net.write(client, data))
    let second = spawn(net.write(client, []))
    try await net.close(client)
    try await second
    return await first

async fn main() -> Result[None, NetError]:
    let server = try await open()
    let data = doubled('0123456789abcdef', 17)
    let giving = spawn(give(server, data))
    let s = try await call(server)
    let count: int64 = 0
    loop:
        let part = try await net.read(s, 50000)
        if part is None:
            break
        count := count + len(part ?? [])
    print(count == len(data))
    try await giving
    # The client only writes, and closes at once. All of it arrives.
    let writer = try await start(server, data)
    print(writer == len(data))
    return Ok(None)

async fn take(server: TcpListener) -> Result[int64, NetError]:
    let client = try await net.accept(server)
    let count: int64 = 0
    loop:
        let part = try await net.read(client, 65536)
        if part is None:
            break
        count := count + len(part ?? [])
    try await net.close(client)
    return Ok(count)

async fn start(server: TcpListener, data: list[byte]) -> Result[int64, NetError]:
    let taking = spawn(take(server))
    let s = try await call(server)
    try await net.write(s, data)
    try await net.close(s)
    return await taking
""",
        authority,
    )
    run_with_asan(tmp_path, source, "true\ntrue\n")


def test_what_waits_for_a_greeting_can_be_cancelled(tmp_path: Path, authority: Authority) -> None:
    source = IMPORTS + with_files(
        PAIR
        + """async fn outcome(name: string, work: Task[Result[None, NetError]]) -> None:
    let said = 'cancelled'
    try:
        said := word(await work)
    finally:
        print(`{name} {said}`)

async fn main() -> Result[None, NetError]:
    let server = try await open()
    # A client that never greets, because it has no TLS.
    let silent = try await net.connect('127.0.0.1', net.port(server))
    let client = try await net.accept(server)
    let first = spawn(outcome('first', net.write(client, encoding.utf8('a'))))
    let second = spawn(outcome('second', net.write(client, encoding.utf8('b'))))
    let third = spawn(outcome('third', net.write(client, encoding.utf8('c'))))
    let reading = spawn(net.read(client, 9))
    await pause(20)
    cancel(first)
    cancel(third)
    cancel(reading)
    await pause(20)
    let closing = spawn(outcome('close', net.close(client)))
    await pause(20)
    print('the close waits')
    cancel(second)
    await closing
    print(shown(await net.read(silent, 9)))

    # The same, but the close is what stops.
    let other = try await net.connect('127.0.0.1', net.port(server))
    let slow = try await net.accept(server)
    let writing = spawn(outcome('write', net.write(slow, encoding.utf8('a'))))
    await pause(20)
    let stopping = spawn(outcome('close', net.close(slow)))
    await pause(20)
    cancel(stopping)
    await pause(20)
    print(shown(await net.read(other, 9)))
    # No greeting is needed to close.
    let third_client = try await net.connect('127.0.0.1', net.port(server))
    let unused = try await net.accept(server)
    print(word(await net.close(unused)))
    print(shown(await net.read(third_client, 9)))
    return Ok(None)
""",
        authority,
    )
    expected = """first cancelled
third cancelled
the close waits
second cancelled
close Other { errno: 0 }
EOF
close cancelled
write cancelled
EOF
ok
EOF
"""
    run_with_asan(tmp_path, source, expected)


def test_many_clients_at_once(tmp_path: Path, authority: Authority) -> None:
    source = IMPORTS + with_files(
        PAIR
        + """async fn echo(client: TcpStream) -> Result[None, NetError]:
    loop:
        let data = try await net.read(client, 7)
        if data is None:
            break
        try await net.write(client, data ?? [])
    return await net.close(client)

async fn serve(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(echo(try await net.accept(server)))

async fn talk(server: TcpListener, n: int32) -> Result[bool, NetError]:
    let s = try await call(server)
    let said = `I am number {n} of many`
    let heard = ''
    try await net.write(s, encoding.utf8(said))
    loop:
        if len(heard) >= len(said):
            break
        heard := `{heard}{encoding.from_utf8_lossy((try await net.read(s, 100)) ?? [])}`
    try await net.close(s)
    return Ok(heard == said)

async fn main() -> Result[None, NetError]:
    let server = try await open()
    let _ = spawn(serve(server))
    let good = 0
    let tasks: list[Task[Result[bool, NetError]]] = []
    for n in 0..60:
        tasks.append(spawn(talk(server, n)))
    for task in tasks:
        if try await task:
            good := good + 1
    net.stop(server)
    print(good)
    return Ok(None)
""",
        authority,
    )
    run_with_asan(tmp_path, source, "60\n")
