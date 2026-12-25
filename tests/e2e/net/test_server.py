"""The servers of `std.network.net`: listen, accept, port and stop, natively and under AddressSanitizer.

Each program has its clients in itself, at a port that the system chooses.
Coverage program: docs/examples/04-expert/21g-tcp-server.sl.
"""

import resource
import socket
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP, binaries, run_with_asan
from tests.e2e.net.servers import reset

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# A program that loses a client waits for ever. These take less than a second when nothing is wrong.
LIMIT_SECONDS = 45

IMPORTS = """import std.formats.encoding as encoding
import std.files.io as io
import std.chrono.time as time
import std.network.net as net
from std.files.io import IoError
from std.network.net import NetError, TcpListener, TcpStream

async fn say(stream: TcpStream, text: string) -> Result[None, NetError]:
    return await net.write(stream, encoding.utf8(text))

async fn hear(stream: TcpStream) -> string:
    return match await net.read(stream, 100):
        Err(e) => `{e.reason}`
        Ok(data) => data is None ? 'EOF' : encoding.from_utf8_lossy(data ?? [])

# What a client that says its name gets from the server, or why it could not connect.
async fn call(port: int32, name: string) -> Result[TcpStream, NetError]:
    let stream = try await net.connect('127.0.0.1', port)
    try await say(stream, name)
    return Ok(stream)

async fn name_of(result: Result[TcpStream, NetError]) -> string:
    return match result:
        Err(e) => `{e.reason}`
        Ok(client) => await hear(client)

async fn wait_for(label: string, server: TcpListener) -> None:
    let outcome = 'cancelled'
    try:
        outcome := await name_of(await net.accept(server))
    finally:
        print(`{label} {outcome}`)

async fn refusal(port: int32) -> string:
    return match await net.connect('127.0.0.1', port):
        Ok(_) => 'connected'
        Err(e) => `{e.reason}`

"""
MAIN = """async fn main() -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', 0)
    let port = net.port(server)
"""


def test_an_echo_and_a_port_that_is_free_again(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn echo(client: TcpStream) -> Result[None, NetError]:
    loop:
        let data = try await net.read(client, 4)
        if data is None:
            break
        try await net.write(client, data ?? [])
    return await net.close(client)

async fn round(port: int32) -> Result[int32, NetError]:
    affine let server = try await net.listen('127.0.0.1', port)
    let chosen = net.port(server)
    let stream = try await call(chosen, 'hello')
    let serving = spawn(echo(try await net.accept(server)))
    print(`{{await hear(stream)}}{{await hear(stream)}}`)
    net.stop(server)
    try await net.close(stream)
    try await serving
    return Ok(chosen)

# The server closes first, so its end of the connection still winds down when the port is taken again.
async fn server_closes(port: int32) -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', port)
    let stream = try await call(port, 'bye')
    let client = try await net.accept(server)
    print(await hear(client))
    try await net.close(client)
    print(await hear(stream))
    try await net.close(stream)
    net.stop(server)
    return Ok(None)

{MAIN}    net.stop(server)
    try await server_closes(port)
    try await server_closes(port)
    print((try await round(port)) == port)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "bye\nEOF\n" * 2 + "hello\ntrue\n")


def test_listen_reports_why_it_failed(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn show(host: string, port: int32) -> None:
    let named = `port {{port}}`
    match await net.listen(host, port):
        Ok(_) => print('listens')
        Err(e) => print(`{{e.reason}} {{e.message.replace(named, 'port P')}}`)

{MAIN}    await show('127.0.0.1', port)
    await show('0.0.0.0', port)
    await show('127.0.0.1', 65536)
    await show('127.0.0.1', -1)
    await show('', 80)
    await show('a\\0b', 80)
    # Not an address of this machine: it is reserved for documents.
    await show('192.0.2.1', 0)
    net.stop(server)
    await show('0.0.0.0', port)
    return Ok(None)
"""
    expected = (
        "AddressInUse listen '127.0.0.1' port P: address already in use\n"
        "AddressInUse listen '0.0.0.0' port P: address already in use\n"
        + "InvalidArgument listen '127.0.0.1' port P: the port must be between 0 and 65535\n" * 2
        + "InvalidArgument listen '' port P: the host must be a name without NUL characters\n" * 2
        + "Other { errno: 99 } listen '192.0.2.1' port P: address not available\nlistens\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_port_that_needs_a_right(tmp_path: Path) -> None:
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", 1))
        except PermissionError:
            pass
        except OSError:
            pytest.skip("another program has port 1")
        else:
            pytest.skip("this user may take port 1")
    source = f"""{IMPORTS}async fn main() -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', 1)
    return Ok(None)
"""
    for binary in binaries(tmp_path, source):
        result = _run(binary)
        assert (result.returncode, result.stdout) == (1, "")
        assert "PermissionDenied" in result.stderr and "listen '127.0.0.1' port 1: permission denied" in result.stderr


def test_tasks_get_the_clients_in_order_and_stop_ends_the_rest(tmp_path: Path) -> None:
    source = f"""{IMPORTS}{MAIN}    let first = spawn(wait_for('first', server))
    let second = spawn(wait_for('second', server))
    let third = spawn(wait_for('third', server))
    let fourth = spawn(wait_for('fourth', server))
    let a = try await call(port, 'a')
    await first
    cancel(second)
    let b = try await call(port, 'b')
    await third
    let next = spawn(net.accept(server))
    # It has to pass the Task that still waits before it, so it goes to that one.
    let c = try await call(port, 'c')
    await fourth
    let d = try await call(port, 'd')
    let client = try await next
    let waiting = spawn(wait_for('fifth', server))
    let last = spawn(wait_for('sixth', server))
    await time.sleep(time.milliseconds(1))
    net.stop(server)
    net.stop(server)
    print('stopped')
    await waiting
    await last
    await wait_for('late', server)
    print(`{{net.port(server) == port}} {{await refusal(port)}}`)
    # A client that was accepted goes on.
    try await say(client, 'more')
    print(await hear(client))
    print(await hear(d))
    return Ok(None)
"""
    expected = (
        "first a\nsecond cancelled\nthird b\nfourth c\nstopped\nfifth Closed\nsixth Closed\nlate Closed\n"
        "true ConnectionRefused\nd\nmore\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_cancelled_accept_loses_no_client(tmp_path: Path) -> None:
    source = f"""{IMPORTS}# The accept has its client, and the Task that would get it is cancelled first.
async fn forget(server: TcpListener, waiting: list[Task[None]]) -> Result[list[TcpStream], NetError]:
    let port = net.port(server)
    let task = spawn(net.accept(server))
    let forgotten = try await call(port, 'forgotten')
    let other = try await call(port, 'other')
    # The accepts get their clients in order, so `task` has finished when this one has.
    print(await name_of(await net.accept(server)))
    for next in waiting:
        spawn(next)
    await time.sleep(time.milliseconds(1))
    print('forget')
    return Ok([forgotten, other])

{MAIN}    let waiting = spawn(wait_for('waiting', server))
    await time.sleep(time.milliseconds(1))
    cancel(waiting)
    let early = try await call(port, 'early')
    await wait_for('next', server)
    # The client comes back when nobody waits.
    let clients = try await forget(server, [])
    await wait_for('next', server)
    # The same when a Task waits already.
    let last = wait_for('last', server)
    let others = try await forget(server, [last])
    await last
    # A client that comes back to a stopped listener is closed.
    let more = try await forget(server, [])
    net.stop(server)
    print(await hear(more.get(0)))
    await wait_for('stopped', server)
    return Ok(None)
"""
    expected = (
        "waiting cancelled\nnext early\nother\nforget\nnext forgotten\nother\nforget\nlast forgotten\nother\nforget\n"
        "ConnectionReset\nstopped Closed\n"
    )
    for binary in binaries(tmp_path, source):
        result = _run(binary)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


def test_the_last_reference_stops_the_listener(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn drop_with_a_client() -> Result[TcpStream, NetError]:
    let server = try await net.listen('127.0.0.1', 0)
    return await net.connect('127.0.0.1', net.port(server))

async fn drop_with_a_task() -> Result[int32, NetError]:
    let server = try await net.listen('127.0.0.1', 0)
    let _ = spawn(wait_for('kept', server))
    return Ok(net.port(server))

async fn drop_unused() -> Result[int32, NetError]:
    let server = try await net.listen('127.0.0.1', 0)
    let never = net.accept(server)
    cancel(net.accept(server))
    return Ok(net.port(server))

async fn main() -> Result[None, NetError]:
    print(await hear(try await drop_with_a_client()))
    print(await refusal(try await drop_unused()))
    let port = try await drop_with_a_task()
    let stream = try await call(port, 'client')
    print(await hear(stream))
    print(await refusal(port))
    let _ = await net.listen('127.0.0.1', 0)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "ConnectionReset\nConnectionRefused\nkept client\nEOF\nConnectionRefused\n")


@pytest.mark.parametrize("ending", ["exit", "cancel", "global"])
def test_the_program_ends_with_a_listener(tmp_path: Path, ending: str) -> None:
    wait = """    let server = try await net.listen('127.0.0.1', 0)
    let waiting = spawn(wait_for('waiting', server))
    await time.sleep(time.milliseconds(1))
"""
    main = {
        "exit": f"{wait}    process.exit(3)\n",
        # main waits for a cancelled Task, and is cancelled with it. The Tasks that it started go too.
        "cancel": f"{wait}    let cancelled = spawn(time.sleep(time.milliseconds(100000)))\n    cancel(cancelled)\n    await cancelled\n",
        "global": """    keeper.server := try await net.listen('127.0.0.1', 0)
    keeper.itself := keeper
    keeper.client := try await net.connect('127.0.0.1', net.port(keeper.server ?? try await net.listen('::', 0)))
""",
    }[ending]
    source = f"""import std.system.process as process
{IMPORTS}class Keeper:
    server: Option[TcpListener]
    client: Option[TcpStream]
    itself: Option[Keeper]

    fn new() -> None:
        self.server = None
        self.client = None
        self.itself = None

let keeper = Keeper()

async fn main() -> Result[None, NetError]:
{main}    return Ok(None)
"""
    code, expected = {"exit": (3, ""), "cancel": (1, "waiting cancelled\n"), "global": (0, "")}[ending]
    run_with_asan(tmp_path, source, expected, exit_code=code)


def test_a_listener_in_classes_generics_closures_and_modules(tmp_path: Path) -> None:
    (tmp_path / "serving.sl").write_text(f"""module serving
{IMPORTS}export class Base:
    pub server: TcpListener

    pub fn new(server: TcpListener) -> None:
        self.server = server

    pub async fn next(self) -> Result[TcpStream, NetError]:
        return await net.accept(self.server)

export async fn open(host: string = '127.0.0.1') -> Result[TcpListener, NetError]:
    return await net.listen(host, port=0)
""")
    source = f"""{IMPORTS}from serving import Base, open

class Server(Base):
    pub async fn greet(self) -> Result[string, NetError]:
        return Ok(await hear(try await self.next()))

fn first[T](items: list[T]) -> T:
    return items.get(0)

async fn main() -> Result[None, NetError]:
    let server = Server(first([try await open()]))
    let named = {{'main': server.server}}
    let port = named.get('main', server.server) |> net.port()
    let greeting = spawn(server.greet())
    let a = try await call(port, 'class')
    print(try await greeting)
    let accept = lambda => net.accept(server.server)
    let b = try await call(port, 'closure')
    print(await name_of(await accept()))
    let stopping: Callable[TcpListener, None] = net.stop
    stopping(server.server)
    print(await refusal(port))
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "class\nclosure\nConnectionRefused\n")


def test_two_hundred_clients_at_once(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn echo(client: TcpStream) -> Result[None, NetError]:
    loop:
        let data = try await net.read(client, 4096)
        if data is None:
            break
        try await net.write(client, data ?? [])
    return await net.close(client)

async fn serve(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(echo(try await net.accept(server)))

async fn client(port: int32, number: int32) -> Result[int32, NetError]:
    let stream = try await call(port, `{{number}}`)
    let answer = await hear(stream)
    try await net.close(stream)
    return Ok(int32(answer))

{MAIN}    let serving = spawn(serve(server))
    let clients: list[Task[Result[int32, NetError]]] = []
    for number in 0..200:
        clients.append(spawn(client(port, number)))
    let total = 0
    for task in clients:
        total := total + try await task
    print(total)
    net.stop(server)
    print(await serving)
    return Ok(None)
"""
    run_with_asan(
        tmp_path, source, "19900\nErr(NetError { reason: Closed, message: accept: the listener is stopped })\n"
    )


def test_each_end_knows_the_address_of_the_other(tmp_path: Path) -> None:
    source = f"""{IMPORTS}from std.network.net import Address

{MAIN}    let stream = try await net.connect('localhost', port)
    let client = try await net.accept(server)
    print(net.peer(stream) == Address {{ host: '127.0.0.1', port: port }})
    let address = net.peer(client)
    print(`{{address.host}} {{address.port > 0 and address.port != port}}`)
    # A program writes it to its log after the end, too.
    try await net.close(client)
    try await net.close(stream)
    print(net.peer(client) == address)
    # A client that comes back to the listener keeps its address.
    let returned = [spawn(net.accept(server))]
    let second = try await net.connect('127.0.0.1', port)
    await time.sleep(time.milliseconds(5))
    let place = net.peer(second)
    returned.clear()
    print(net.peer(try await net.accept(server)).host == place.host)
    let clients = {{address: 1}}
    print(clients.get(address, 0))
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "true\n127.0.0.1 true\ntrue\ntrue\n1\n")


def test_every_network_includes_ipv4(tmp_path: Path) -> None:
    try:
        with socket.create_server(("::1", 0), family=socket.AF_INET6):
            pass
    except OSError:
        pytest.skip("this machine has no IPv6")
    source = f"""{IMPORTS}async fn main() -> Result[None, NetError]:
    let server = try await net.listen('::', 0)
    for host in ['::1', '127.0.0.1']:
        let stream = try await net.connect(host, net.port(server))
        try await say(stream, host)
        let client = try await net.accept(server)
        print(`{{net.peer(stream).host}} {{net.peer(client).host}} {{await hear(client)}}`)
    net.stop(server)
    let only = try await net.listen('::1', 0)
    print(await refusal(net.port(only)))
    let stream = try await net.connect('::1', net.port(only))
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "::1 ::1 ::1\n127.0.0.1 127.0.0.1 127.0.0.1\nConnectionRefused\n")


def _run(binary: Path, **options: object) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(binary)],
        env={"ASAN_OPTIONS": ASAN_OPTIONS},
        capture_output=True,
        text=True,
        check=False,
        timeout=LIMIT_SECONDS,
        **options,  # type: ignore[call-overload]
    )
    assert result.returncode != 99 and "Sanitizer" not in result.stderr, result.stderr
    return result


def test_no_free_descriptor_turns_the_clients_away(tmp_path: Path) -> None:
    source = f"""{IMPORTS}# Each connection to `sink` takes one descriptor.
async fn take_all(sink: TcpListener, taken: list[TcpStream]) -> Result[None, NetError]:
    loop:
        taken.append(try await net.connect('127.0.0.1', net.port(sink)))

{MAIN}    let sink = try await net.listen('127.0.0.1', 0)
    let waiting = spawn(net.accept(server))
    let behind = spawn(wait_for('behind', server))
    await time.sleep(time.milliseconds(1))
    let taken: list[TcpStream] = []
    print(await take_all(sink, taken))
    taken.pop()
    let turned_away = try await net.connect('127.0.0.1', port)
    match await waiting:
        Ok(_) => print('accepted')
        Err(e) => print(`{{e.reason}} {{e.message}}`)
    print(await hear(turned_away))
    # A server goes on: the next accept waits for a new client.
    taken.clear()
    let stream = try await call(port, 'second')
    await behind
    return Ok(None)
"""
    expected = "Other { errno: 24 } accept: too many open files\nEOF\nbehind second\n"
    limits = (64, resource.getrlimit(resource.RLIMIT_NOFILE)[1])
    for binary in binaries(tmp_path, source):
        result = _run(binary, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, limits))
        full, _, output = result.stdout.partition("\n")
        assert "too many open files" in full
        assert (result.returncode, output, result.stderr) == (0, expected, "")


def test_a_listener_has_a_spare_descriptor_or_does_not_start(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn take_all(sink: TcpListener, taken: list[TcpStream]) -> Result[None, NetError]:
    loop:
        taken.append(try await net.connect('127.0.0.1', net.port(sink)))

async fn main() -> Result[None, NetError]:
    let sink = try await net.listen('127.0.0.1', 0)
    let taken: list[TcpStream] = []
    print(await take_all(sink, taken))
    # One free descriptor is enough for the socket and not for the spare.
    taken.pop()
    await time.sleep(time.milliseconds(1))
    match await net.listen('127.0.0.1', 0):
        Ok(_) => print('listens')
        Err(e) => print(`{{e.reason}}`)
    return Ok(None)
"""
    limits = (64, resource.getrlimit(resource.RLIMIT_NOFILE)[1])
    for binary in binaries(tmp_path, source):
        result = _run(binary, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, limits))
        assert (result.returncode, result.stdout.splitlines()[1:]) == (0, ["Other { errno: 24 }"]), result.stderr


def test_a_lost_spare_descriptor_is_replaced(tmp_path: Path) -> None:
    told = tmp_path / "port"
    source = f"""{IMPORTS}async fn take_all(sink: TcpListener, taken: list[TcpStream]) -> Result[None, NetError]:
    loop:
        taken.append(try await net.connect('127.0.0.1', net.port(sink)))

{MAIN}    let sink = try await net.listen('127.0.0.1', 0)
    print(await io.write_text('{told}', `{{port}}`))
    let control = try await net.accept(server)
    try await say(control, 'ready')
    print(await hear(control))
    print(await name_of(await net.accept(server)))
    try await say(control, 'failed')
    print(await hear(control))
    let first = try await net.accept(server)
    let taken: list[TcpStream] = []
    let _ = await take_all(sink, taken)
    try await say(control, 'full')
    print(await name_of(await net.accept(server)))
    print(await hear(control))
    return Ok(None)
"""
    full = "Other { errno: 24 }\n"
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    for binary in binaries(tmp_path, source):
        told.unlink(missing_ok=True)
        with subprocess.Popen(
            [str(binary)],
            env={"ASAN_OPTIONS": ASAN_OPTIONS},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as program:
            try:
                while not (told.exists() and told.read_text()):
                    assert program.poll() is None
                    time.sleep(0.01)
                address = ("127.0.0.1", int(told.read_text()))
                with socket.create_connection(address, 20) as control:
                    assert control.recv(100) == b"ready"
                    # Under this limit nothing can be opened, so the listener gives its spare up and gets none back.
                    resource.prlimit(program.pid, resource.RLIMIT_NOFILE, (3, hard))
                    with socket.create_connection(address, 20):
                        control.sendall(b"low")
                        assert control.recv(100) == b"failed"
                        resource.prlimit(program.pid, resource.RLIMIT_NOFILE, (64, hard))
                        control.sendall(b"high")
                        assert control.recv(100) == b"full"
                        with socket.create_connection(address, 20) as turned_away:
                            assert turned_away.recv(100) == b""
                        control.sendall(b"end")
                        output, errors = program.communicate(timeout=20)
            finally:
                program.kill()
        assert (program.returncode, output, errors) == (0, f"Ok(None)\nlow\n{full}high\n{full}end\n", "")


def test_a_client_that_left_is_skipped(tmp_path: Path) -> None:
    told = tmp_path / "port"
    source = f"""{IMPORTS}{MAIN}    print(await io.write_text('{told}', `{{port}}`))
    let _ = await io.read_line()
    print(await name_of(await net.accept(server)))
    print(await name_of(await net.accept(server)))
    return Ok(None)
"""
    for binary in binaries(tmp_path, source):
        told.unlink(missing_ok=True)
        with subprocess.Popen(
            [str(binary)],
            env={"ASAN_OPTIONS": ASAN_OPTIONS},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as program:
            while not told.exists():
                assert program.poll() is None
                time.sleep(0.01)
            address = ("127.0.0.1", int(told.read_text()))
            left = socket.create_connection(address)
            left.sendall(b"left")
            reset(left)
            # This one has finished what it had to say, and still counts.
            with socket.create_connection(address) as finished, socket.create_connection(address) as open_client:
                finished.sendall(b"finished")
                finished.shutdown(socket.SHUT_WR)
                open_client.sendall(b"open")
                output, errors = program.communicate("go\n", timeout=LIMIT_SECONDS)
        assert (program.returncode, output, errors) == (0, "Ok(None)\nfinished\nopen\n", "")


SHARED = f"""{IMPORTS}# Answer each client with a name until the listener stops.
async fn serve(server: TcpListener, name: string) -> Result[None, NetError]:
    loop:
        let client = try await net.accept(server)
        try await say(client, name)
        try await net.close(client)

# Connect until each of the names has answered. The system chooses who gets a client.
async fn hear_all(port: int32, names: set[string]) -> Result[None, NetError]:
    let silent = names.clone()
    loop len(silent) > 0:
        silent.remove(await hear(try await net.connect('127.0.0.1', port)))
    return Ok(None)

async fn listens(port: int32, shared: bool) -> string:
    return match await net.listen('127.0.0.1', port, shared):
        Ok(_) => 'listens'
        Err(e) => `{{e.reason}}`

"""


def test_a_shared_port_needs_shared_on_every_side(tmp_path: Path) -> None:
    source = f"""{SHARED}async fn main() -> Result[None, NetError]:
    let shared = try await net.listen('127.0.0.1', 0, shared=true)
    let alone = try await net.listen('127.0.0.1', 0, shared=false)
    for say in [true, false]:
        print(await listens(net.port(shared), say))
        print(await listens(net.port(alone), say))
    let other = try await net.listen('127.0.0.1', net.port(shared), shared=true)
    let _ = spawn(serve(shared, 'one'))
    let _ = spawn(serve(other, 'two'))
    try await hear_all(net.port(shared), {{'one', 'two'}})
    # The other one goes on alone.
    net.stop(shared)
    for _ in 0..20:
        print(await hear(try await net.connect('127.0.0.1', net.port(other))))
    net.stop(other)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "listens\nAddressInUse\nAddressInUse\nAddressInUse\n" + "two\n" * 20)


def test_two_processes_share_a_port(tmp_path: Path) -> None:
    source = f"""import std.system.env as env
import std.system.process as process
from std.system.process import Pipe, ProcessError, Stdio
{SHARED}async fn child(port: int32, name: string) -> Result[None, NetError]:
    print(await listens(port, false))
    let server = try await net.listen('127.0.0.1', port, shared=true)
    let _ = spawn(serve(server, name))
    # Until the parent closes the pipe.
    let _ = await io.read_line()
    net.stop(server)
    return Ok(None)

async fn parent(server: TcpListener) -> Result[None, ProcessError]:
    let port = net.port(server)
    let started = try await process.start('/proc/self/exe', [string(port)], stdin=Stdio.Pipe)
    print(await hear_all(port, {{'parent', 'child'}}))
    let pipe = process.stdin(started)
    if pipe is Pipe:
        print(await process.close(pipe))
    print(process.success(try await process.wait(started)))
    return Ok(None)

async fn main() -> Result[None, NetError]:
    let arguments = env.args()
    if len(arguments) > 0:
        return await child(int32(arguments.get(0)), 'child')
    let server = try await net.listen('127.0.0.1', 0, shared=true)
    let _ = spawn(serve(server, 'parent'))
    print(await parent(server))
    net.stop(server)
    return Ok(None)
"""
    # The child writes what it printed when it ends, before the parent does.
    run_with_asan(tmp_path, source, "AddressInUse\n" + "Ok(None)\n" * 2 + "true\nOk(None)\n")


def test_tasks_that_wait_get_their_clients_in_one_turn(tmp_path: Path) -> None:
    """With one client for each turn, new clients of a busy program would wait for seconds."""
    source = f"""{IMPORTS}class Turns:
    pub count: int32 = 0
    pub done: bool = false

    pub async fn go(self) -> None:
        loop not self.done:
            self.count += 1
            await time.sleep(time.milliseconds(0))

{MAIN}    let clients: list[TcpStream] = []
    for _ in 0..100:
        clients.append(try await net.connect('127.0.0.1', port))
    let turns = Turns()
    let ticking = spawn(turns.go())
    let waiting: list[Task[Result[TcpStream, NetError]]] = []
    for _ in 0..100:
        waiting.append(spawn(net.accept(server)))
    for one in waiting:
        clients.append(try await one)
    turns.done := true
    await ticking
    # It took 95 turns with one client for each.
    print(turns.count < 20)
    return Ok(None)
"""
    for binary in binaries(tmp_path, source):
        result = _run(binary)
        assert (result.returncode, result.stdout, result.stderr) == (0, "true\n", "")
