"""TCP servers in workers: a listener ends with its worker, and `shared` listeners divide the clients.

docs/examples/04-expert/21g-tcp-server.sl
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.workers.programs import build, run, run_everywhere, run_with_tsan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = """import std.formats.encoding as encoding
import std.files.io as io
import std.chrono.time as time
import std.network.net as net
from std.files.io import IoError
from std.network.net import NetError, TcpListener, TcpStream

"""


@pytest.mark.parametrize("ending", ["returns", "traps", "cancelled"])
def test_a_listener_ends_with_its_worker(tmp_path: Path, ending: str) -> None:
    source = f"""{IMPORTS}class Keeper:
    server: Option[TcpListener]

    fn new() -> None:
        self.server = None

let keeper = Keeper()

async fn take_all(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = try await net.accept(server)

async fn entry(job: tuple[int32, string]) -> Result[None, NetError]:
    let (port, ending) = job
    let server = try await net.listen('127.0.0.1', port)
    # Nothing drops this reference before the end of the worker.
    keeper.server := server
    if ending == 'returns':
        return Ok(None)
    let _ = spawn(take_all(server))
    await time.sleep(time.milliseconds(1))
    if ending == 'traps':
        print([port].get(5))
    await time.sleep(time.milliseconds(100000))
    return Ok(None)

async fn free_port() -> Result[int32, NetError]:
    let server = try await net.listen('127.0.0.1', 0)
    return Ok(net.port(server))

async fn is_refused(port: int32) -> bool:
    return match await net.connect('127.0.0.1', port):
        Ok(_) => false
        Err(_) => true

async fn run(port: int32, ending: string) -> Result[string, WorkerError]:
    let started = try worker.spawn(entry, (port, ending))
    if ending == 'cancelled':
        loop await is_refused(port):
            continue
        worker.cancel(started)
    return Ok(match await worker.join(started):
        Ok(_) => 'ended'
        Err(e) => `{{e.reason}}`)

async fn main() -> Result[None, NetError]:
    let port = try await free_port()
    print(await run(port, '{ending}'))
    # The port is free again.
    let server = try await net.listen('127.0.0.1', port)
    return Ok(None)
"""
    if ending == "traps":
        # A trap leaves the memory of its worker behind, so there is no run under AddressSanitizer.
        result = run(build(tmp_path, source))
        stderr = "worker trapped: Runtime error: list.get: index 5 out of range for length 1\n"
        assert (result.returncode, result.stdout, result.stderr) == (0, "Ok(Trapped)\n", stderr)
        run_with_tsan(tmp_path, result.stdout, stderr=stderr)
    else:
        run_everywhere(tmp_path, source, "Ok(ended)\n" if ending == "returns" else "Ok(Cancelled)\n")


def test_workers_share_a_port(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn serve(server: TcpListener, name: string) -> Result[None, NetError]:
    loop:
        let client = try await net.accept(server)
        try await net.write(client, encoding.utf8(name))
        try await net.close(client)

async fn work(job: tuple[int32, string]) -> Result[None, NetError]:
    let (port, name) = job
    return await serve(try await net.listen('127.0.0.1', port, shared=true), name)

async fn answer(port: int32) -> Result[string, NetError]:
    let client = try await net.connect('127.0.0.1', port)
    return Ok(encoding.from_utf8_lossy((try await net.read(client, 100)) ?? []))

# The system chooses who gets a client, so ask until each has answered.
async fn hear_all(port: int32) -> Result[None, NetError]:
    let silent = {{'main', 'one', 'two'}}
    loop len(silent) > 0:
        silent.remove(try await answer(port))
    return Ok(None)

async fn run(port: int32) -> Result[None, WorkerError]:
    let one = try worker.spawn(work, (port, 'one'))
    let two = try worker.spawn(work, (port, 'two'))
    print(await hear_all(port))
    for started in [one, two]:
        worker.cancel(started)
        match await worker.join(started):
            Ok(_) => print('ended')
            Err(e) => print(e.reason)
    return Ok(None)

async fn main() -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', 0, shared=true)
    let _ = spawn(serve(server, 'main'))
    print(await run(net.port(server)))
    net.stop(server)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "Ok(None)\nCancelled\nCancelled\nOk(None)\n")
