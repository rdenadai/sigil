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
