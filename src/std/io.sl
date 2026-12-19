module std.io

export record IoError:
    code: string
    message: string
