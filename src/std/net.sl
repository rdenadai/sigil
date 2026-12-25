module std.net

export enum NetReason:
    InvalidArgument
    DnsFailed
    ConnectionRefused
    ConnectionReset
    NetworkUnreachable
    TimedOut
    Closed
    Backpressure
    AddressInUse
    PermissionDenied
    TlsFailed
    Other { errno: int32 }

export record NetError:
    reason: NetReason
    message: string

export record Address:
    host: string
    port: int32

# Who is at the other end. The answer stays the same after the connection has ended.
export fn peer(stream: TcpStream) -> Address:
    return Address { host: peer_host(stream), port: peer_port(stream) }

# All of `count` bytes, or an error when the peer finishes before. A `count` that comes from the peer takes no memory
# before its bytes arrive.
export async fn read_exact(stream: TcpStream, count: int64) -> Result[list[byte], NetError]:
    if count < 0:
        return Err(NetError {
            reason: NetReason.InvalidArgument,
            message: 'read_exact: the count must not be negative'
        })
    let found: list[byte] = []
    loop found.len() < count:
        let missing = count - found.len()
        let data = try await read(stream, missing < 65536 ? int32(missing) : 65536)
        if data is None:
            return Err(NetError {
                reason: NetReason.Closed,
                message: `read_exact: expected {count} {count == 1 ? 'byte' : 'bytes'} but the peer finished after {found.len()}`
            })
        let piece = data ?? []
        append_bytes(found, piece, 0, piece.len())
    return Ok(found)
