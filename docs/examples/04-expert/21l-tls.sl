# An encrypted connection with TLS. The program makes a certificate for this machine
# with the openssl command, serves with it, and calls itself.
import std.formats.encoding as encoding
import std.network.net as net
import std.system.process as process
from std.network.net import NetError, TcpListener, TcpStream
from std.system.process import ProcessError

# A certificate for 'localhost' that is good for one day. A real one comes from an authority.
async fn make_certificate(folder: string) -> Result[bool, ProcessError]:
    let made = try await process.run('openssl', [
        'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '1',
        '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
        '-keyout', `{folder}/key.pem`, '-out', `{folder}/cert.pem`,
    ])
    return Ok(process.success(made.status))

# Nothing here knows of TLS: the connection is a TcpStream like any other.
async fn greet(client: TcpStream) -> Result[None, NetError]:
    let name = try await net.read(client, 100)
    try await net.write(client, encoding.utf8(`hello {encoding.from_utf8_lossy(name ?? [])}`))
    return await net.close(client)

async fn serve(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(greet(try await net.accept(server)))

async fn ask(host: string, port: int32, trust: string) -> Result[string, NetError]:
    let stream = try await net.connect(host, port, tls=true, trust=trust)
    try await net.write(stream, encoding.utf8('Ana'))
    let answer = try await net.read(stream, 100)
    try await net.close(stream)
    return Ok(encoding.from_utf8_lossy(answer ?? []))

async fn refused(host: string, port: int32, trust: string) -> None:
    match await ask(host, port, trust):
        Ok(answer) => print(answer)
        Err(error) => print(`{error.reason}: {error.message.split(': ').get(1)}`)

async fn talk(folder: string) -> Result[None, NetError]:
    let certificate = `{folder}/cert.pem`
    let server = try await net.listen('127.0.0.1', 0, certificate=certificate, key=`{folder}/key.pem`)
    let _ = spawn(serve(server))
    let port = net.port(server)
    print(try await ask('localhost', port, certificate))
    # The certificate says 'localhost', and nobody that the system trusts has signed it.
    await refused('127.0.0.1', port, certificate)
    await refused('localhost', port, '')
    net.stop(server)
    return Ok(None)

async fn main() -> Result[None, ProcessError]:
    let folder = encoding.from_utf8_lossy((try await process.run('mktemp', ['-d'])).stdout).trim()
    if try await make_certificate(folder):
        match await talk(folder):
            Ok(_) => print('done')
            Err(error) => print(error.message)
    let _ = try await process.run('rm', ['-r', folder])
    return Ok(None)
