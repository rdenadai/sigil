# Bytes as text and back: UTF-8, hex and base64

import std.formats.encoding as encoding
from std.formats.encoding import EncodingError

# The value is ready when the program starts.
const MARK = comptime encoding.hex(encoding.utf8('ok'))

pure fn describe(found: Result[list[byte], EncodingError]) -> string:
    return match found:
        Ok(data) => `{data.len()} bytes`
        Err(error) => error.message

fn main() -> Result[None, Error]:
    print(MARK)

    # Text is stored as UTF-8, where a letter can take more than one byte.
    let data = encoding.utf8('olá')
    print(data)
    print(encoding.hex(data))
    print(encoding.base64(data))
    print(encoding.base64_url([byte(251), byte(255)]))  # for a link or a file name

    let read = try encoding.from_base64('b2zDoQ==')
    print(try encoding.from_utf8(read))

    # Reading is strict: a damaged text is an error that says where.
    print(describe(encoding.from_hex('6f6C')))
    print(describe(encoding.from_hex('6f6')))
    print(describe(encoding.from_base64('b2zD oQ==')))
    print(describe(encoding.from_base64('b2zD\noQ=='.replace('\n', ''))))

    # Bytes that are not UTF-8
    let damaged = [byte(111), byte(255), byte(107)]
    print(encoding.from_utf8_lossy(damaged))
    match encoding.from_utf8(damaged):
        Ok(text) => print(text)
        Err(error) => print(`{error.message} (position {error.position})`)
    return Ok(None)
