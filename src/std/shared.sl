module std.shared

export enum SharedReason:
    InvalidArgument
    NotFound
    AlreadyExists
    PermissionDenied
    Other { errno: int32 }

export record SharedError:
    reason: SharedReason
    message: string
