# Whole files in async code. Other Tasks run while a file is read or written.

import std.files.io as io
import std.chrono.time as time
from std.files.io import IoError

# With `atomic`, the target has its old content or all the new one, whatever happens.
async fn copy(source: string, target: string) -> Result[int64, IoError]:
    let data = try await io.read_bytes(source)
    try await io.write_bytes(target, data, atomic=true)
    return Ok(len(data))

async fn main() -> Result[None, IoError]:
    let first = '/tmp/sigil-example-first.txt'
    let second = '/tmp/sigil-example-second.txt'
    try await io.write_text(first, 'olá')

    let copied = spawn(copy(first, second))
    let pause = spawn(time.sleep(time.milliseconds(1)))
    print(try await copied)
    await pause
    print(try await io.read_text(second))

    match await io.read_text('/tmp'):
        Err(error) => print(error.reason)
        _ => print('read')
    return Ok(None)
