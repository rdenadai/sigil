# A service that stops when somebody asks: it takes no new clients, and answers the ones it has.
import std.formats.encoding as encoding
import std.network.net as net
import std.system.process as process
import std.chrono.time as time
from std.network.net import NetError, TcpListener, TcpStream

async fn answer(client: TcpStream) -> Result[None, NetError]:
    let question = (try await net.read(client, 100)) ?? []
    # The signal comes in the middle of this work.
    await time.sleep(time.milliseconds(300))
    try await net.write(client, question)
    return await net.close(client)

async fn serve(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(answer(try await net.accept(server)))

async fn ask(port: int32, question: string) -> Result[string, NetError]:
    let stream = try await net.connect('127.0.0.1', port)
    try await net.write(stream, encoding.utf8(question))
    return Ok(encoding.from_utf8_lossy((try await net.read(stream, 100)) ?? []))

# What systemd, Docker, or `kill` in a terminal does. Ctrl+C sends SIGINT instead.
async fn ask_to_stop() -> None:
    await time.sleep(time.milliseconds(100))
    let _ = await process.run('kill', ['-TERM', `{process.id()}`])

# This work has no end, so only the limit stops it.
async fn count_for_ever() -> None:
    try:
        loop:
            await time.sleep(time.seconds(1))
    finally:
        print('the counter is saved')

async fn main() -> Result[None, Error]:
    let stop = process.wait_for_stop()
    let server = try await net.listen('127.0.0.1', 0)
    let port = net.port(server)
    let _ = spawn(serve(server))
    let answered = spawn(ask(port, 'are you there?'))
    let counting = spawn(count_for_ever())
    let _ = spawn(ask_to_stop())

    print((await stop) == process.SIGTERM)
    net.stop(server)
    process.finish_within(time.seconds(10))

    # The client from before has its answer, and a new one is refused.
    print(try await answered)
    match await ask(port, 'and now?'):
        Ok(_) => print('answered')
        Err(error) => print(error.reason)

    # Without this line the program would need the 10 seconds, and end with status 1.
    cancel(counting)
    return Ok(None)
