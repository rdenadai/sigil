# Whole files in async code. Other Tasks run while a file is read or written.

import std.io as io
from std.io import IoError

async fn copy(source: string, target: string) -> Result[int32, IoError]:
    let data = try await io.read_file(source)
    try await io.write_file(target, data)
    return Ok(len(data))

async fn main() -> Result[None, IoError]:
    let first = '/tmp/sigil-example-first.txt'
    let second = '/tmp/sigil-example-second.txt'
    try await io.write_file(first, io.encode_utf8('olá'))

    let copied = spawn(copy(first, second))
    let pause = spawn(io.sleep(1))
    print(try await copied)
    try await pause
    # The content is bytes. This gives text.
    print(io.decode_utf8(try await io.read_file(second)))

    match await io.read_file('/tmp'):
        Err(error) => print(error.code)
        _ => print('read')
    return Ok(None)
