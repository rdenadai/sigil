# A server and its clients in one program. The server adds the numbers that each
# client sends, and every client has a Task of its own.
import std.formats.encoding as encoding
import std.network.net as net
from std.network.net import NetError, TcpListener, TcpStream

# One read is not one message, so collect the bytes until the client has said ";".
async fn read_request(client: TcpStream) -> Result[string, NetError]:
    let bytes: list[byte] = []
    loop:
        let data = try await net.read(client, 1024)
        if data is list[byte]:
            for value in data:
                bytes.append(value)
        else:
            break
        if bytes.contains(byte(59)):
            break
    return Ok(encoding.from_utf8_lossy(bytes))

async fn answer(client: TcpStream) -> Result[None, NetError]:
    let total = 0
    for number in (try await read_request(client)).split(';').get(0).split(' '):
        total += int32(number)
    try await net.write(client, encoding.utf8(`{total}`))
    return await net.close(client)

# Take clients until the listener stops. A client that fails ends only its own Task.
async fn serve(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(answer(try await net.accept(server)))

async fn ask(port: int32, numbers: string) -> Result[string, NetError]:
    let stream = try await net.connect('127.0.0.1', port)
    try await net.write(stream, encoding.utf8(`{numbers};`))
    let sum = try await read_request(stream)
    try await net.close(stream)
    return Ok(sum)

async fn main() -> Result[None, NetError]:
    # 127.0.0.1 is this machine only, and port 0 lets the system choose a free one.
    let server = try await net.listen('127.0.0.1', 0)
    let port = net.port(server)
    let serving = spawn(serve(server))

    # Both clients are there at the same time.
    let first = spawn(ask(port, '1 2 3'))
    let second = spawn(ask(port, '40 2'))
    print(`second: {try await second}`)
    print(`first: {try await first}`)

    # Without `shared=true` on both sides, one port has one listener.
    match await net.listen('127.0.0.1', port):
        Ok(_) => print('two listeners')
        Err(error) => print(error.reason)

    # The accept that waits ends with an error, and with it the loop of the server.
    net.stop(server)
    match await serving:
        Ok(_) => print('done')
        Err(error) => print(error.reason)
    match await net.connect('127.0.0.1', port):
        Ok(_) => print('connected')
        Err(error) => print(error.reason)
    return Ok(None)
