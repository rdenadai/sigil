# Time limits: a server that does not wait for a silent client, and one limit for several steps.
import std.formats.encoding as encoding
import std.network.net as net
import std.chrono.time as time
from std.network.net import TcpListener, TcpStream
from std.chrono.time import Duration

async fn read_name(client: TcpStream) -> Result[string, Error]:
    # The first `try` is for the limit, the second one for the read.
    let read = try await time.timeout(net.read(client, 100), time.milliseconds(50))
    return Ok(encoding.from_utf8_lossy((try read) ?? []))

async fn greet(client: TcpStream) -> Result[None, Error]:
    let name = try await read_name(client)
    try await net.write(client, encoding.utf8(`hello {name}`))
    return Ok(None)

async fn serve(server: TcpListener, clients: int32) -> Result[None, Error]:
    for _ in 0..clients:
        match await greet(try await net.accept(server)):
            Ok(_) => print('answered')
            Err(error) => print(error.message)
    return Ok(None)

async fn cook(step: string, length: Duration) -> string:
    try:
        await time.sleep(length)
        return `{step} is ready`
    finally:
        print(`{step}: the kitchen is clean`)

# All the steps have one limit when they are in one function.
async fn dinner(length: Duration) -> string:
    print(await cook('soup', time.milliseconds(1)))
    return await cook('fish', length)

async fn main() -> Result[None, Error]:
    let server = try await net.listen('127.0.0.1', 0)
    let serving = spawn(serve(server, 2))
    let silent = try await net.connect('127.0.0.1', net.port(server))
    let polite = try await net.connect('127.0.0.1', net.port(server))
    try await net.write(polite, encoding.utf8('Ana'))
    try await serving
    print(encoding.from_utf8_lossy((try await net.read(polite, 100)) ?? []))

    # The work is cancelled at the limit, and its `finally` runs before `timeout` returns.
    for length in [time.milliseconds(1), time.minutes(5)]:
        match await time.timeout(dinner(length), time.milliseconds(100)):
            Ok(dish) => print(dish)
            Err(error) => print(error.message)
    return Ok(None)
