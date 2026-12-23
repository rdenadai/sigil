module std.shared

export record SharedError:
    code: string
    message: string
