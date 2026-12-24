module std.worker

export record WorkerError:
    code: string
    message: string
