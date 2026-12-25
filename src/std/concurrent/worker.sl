module std.concurrent.worker

export enum WorkerReason:
    Trapped
    Cancelled
    Failed
    Closed
    InvalidArgument
    Other { errno: int32 }

export record WorkerError:
    reason: WorkerReason
    message: string

# An Error can be any object, so its message goes to the other worker without it. A join does the same.
export fn sendable[T](result: Result[T, Error]) -> Result[T, WorkerError]:
    return match result:
        Ok(value) => Ok(value)
        Err(error) => Err(WorkerError { reason: WorkerReason.Failed, message: error.message })
