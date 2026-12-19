"""DNS lookups, connections, and their errors, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

import socket
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary
from tests.e2e.net.servers import IMPORTS, Server, check, echo, receive_all, serve

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Prints how a connection attempt ended.
TRY = (
    "async fn attempt(host: string, port: int32) -> None:\n"
    "    match await net.connect(host, port):\n"
    "        Err(e) => print(`{e.code}: {e.message}`)\n"
    "        _ => print('connected')\n\n"
    "async fn lookup(host: string) -> None:\n"
    "    match await net.resolve(host):\n"
    "        Err(e) => print(`{e.code}: {e.message}`)\n"
    "        Ok(addresses) => print(addresses)\n"
    "        _ => print('')\n\n"
)


def run_both(tmp_path: Path, source: str, expected: tuple[int, str, str]) -> None:
    for binary in binaries(tmp_path, IMPORTS + source):
        result = run_asan_binary(binary)
        assert (result.returncode, result.stdout, result.stderr) == expected


def closed_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return listener.getsockname()[1]


def test_invalid_arguments_and_names_that_do_not_resolve(tmp_path: Path) -> None:
    source = TRY + (
        "async fn main() -> None:\n"
        "    await attempt('', 80)\n"
        "    for port in [0, -1, 65536]:\n        await attempt('127.0.0.1', port)\n"
        "    await lookup('')\n"
        "    await lookup(io.decode_utf8([byte(97), byte(0), byte(98)]))\n"
        "    let long = 'a'\n"
        "    for i in 0..9:\n        long := `{long}{long}`\n"
        "    match await net.resolve(long):\n"
        "        Err(e) => print(e.code)\n"
        "        _ => print('resolved')\n"
        "    await lookup('nowhere.invalid')\n"
        "    await attempt('nowhere.invalid', 80)\n"
        "    await lookup('127.0.0.1')\n"
        "    await lookup('::1')\n"
    )
    name = "the host must be a name without NUL characters"
    port = "the port must be between 1 and 65535"
    unknown = "unknown node or service"
    expected = (
        f"invalid_argument: connect '' port 80: {name}\n"
        + "".join(f"invalid_argument: connect '127.0.0.1' port {value}: {port}\n" for value in (0, -1, 65536))
        + f"invalid_argument: resolve '': {name}\n" * 2
        + "invalid_argument\n"
        + f"dns_failed: resolve 'nowhere.invalid': {unknown}\n"
        + f"dns_failed: connect 'nowhere.invalid' port 80: {unknown}\n"
        + "[127.0.0.1]\n[::1]\n"
    )
    run_both(tmp_path, source, (0, expected, ""))


def test_a_refused_connection_ends_async_main(tmp_path: Path) -> None:
    port = closed_port()
    source = (
        "async fn main() -> Result[None, NetError]:\n"
        f"    let s = try await net.connect('127.0.0.1', {port})\n"
        "    print('never')\n"
        "    return Ok(None)\n"
    )
    error = f"net error [connection_refused]: connect '127.0.0.1' port {port}: connection refused\n"
    run_both(tmp_path, source, (1, "", error))


def test_connect_resolves_a_host_name(tmp_path: Path) -> None:
    source = (
        "async fn main() -> Result[None, NetError]:\n"
        "    let addresses = try await net.resolve('localhost')\n"
        "    print(addresses.contains('127.0.0.1'))\n"
        # The resolver may offer ::1 first, where nobody listens.
        "    let s = try await net.connect('localhost', PORT)\n"
        "    try await net.write(s, io.encode_utf8('hi'))\n"
        "    print(shown(await net.read(s, 10)))\n"
        "    return Ok(None)\n"
    )
    with serve(echo) as server:
        check(tmp_path, server, source, "true\n'hi'\n")


def test_cancelled_lookups_and_connections(tmp_path: Path) -> None:
    # A full accept queue drops new connections, so this port neither accepts nor refuses them.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(0)
        port = listener.getsockname()[1]
        waiting = [socket.socket() for _ in range(4)]
        for client in waiting:
            client.setblocking(False)
            client.connect_ex(("127.0.0.1", port))
        source = TRY + (
            "async fn main() -> Result[None, NetError]:\n"
            # Cancelled before they start, while the resolver works, and while the connection waits.
            f"    for milliseconds in [0, 1, 100]:\n"
            f"        let direct = spawn(net.connect('localhost', {port}))\n"
            f"        let awaited = spawn(attempt('127.0.0.1', {port}))\n"
            "        let lookup = spawn(net.resolve('nowhere.invalid'))\n"
            "        if milliseconds > 0:\n            await pause(milliseconds)\n"
            "        cancel(direct)\n"
            "        cancel(awaited)\n"
            "        cancel(lookup)\n"
            "    print('done')\n"
            "    return Ok(None)\n"
        )
        run_both(tmp_path, source, (0, "done\n", ""))
        for client in waiting:
            client.close()


def test_a_connection_that_nobody_takes_is_closed(tmp_path: Path) -> None:
    source = (
        "async fn main() -> Result[None, NetError]:\n"
        "    let _ = spawn(net.connect('127.0.0.1', PORT))\n"
        "    let shared = spawn(net.connect('127.0.0.1', PORT))\n"
        "    let a = try await shared\n"
        "    let b = try await shared\n"
        "    try await net.write(a, io.encode_utf8('a'))\n"
        "    try await net.write(b, io.encode_utf8('b'))\n"
        "    print(word(await net.close(b)))\n"
        "    print(word(await net.write(a, io.encode_utf8('c'))))\n"
        "    return Ok(None)\n"
    )

    def run(server: Server) -> None:
        for binary in binaries(tmp_path, IMPORTS + source.replace("PORT", str(server.port))):
            result = run_asan_binary(binary)
            assert (result.returncode, result.stdout) == (0, "ok\nclosed\n"), result.stderr
            assert sorted(map(str, server.take_results())) == ["b''", "b'ab'"]

    with serve(receive_all) as server:
        run(server)
