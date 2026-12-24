module std.worker

export enum WorkerReason:
    Trapped
    Cancelled
    Closed
    InvalidArgument
    Other { errno: int32 }

export record WorkerError:
    reason: WorkerReason
    message: string
