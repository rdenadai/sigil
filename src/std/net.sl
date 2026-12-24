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
    Other { errno: int32 }

export record NetError:
    reason: NetReason
    message: string
