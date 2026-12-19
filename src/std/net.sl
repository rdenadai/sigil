module std.net

export record NetError:
    code: string
    message: string
