# Read and write gzip: bytes in memory, files, and data that arrives in pieces.

import std.formats.encoding as encoding
import std.files.fs as fs
import std.files.gzip as gzip
from std.files.gzip import GzipError

fn show(result: Result[list[byte], GzipError]) -> None:
    match result:
        Ok(data) => print(encoding.from_utf8_lossy(data))
        Err(error) => print(`{error.reason}: {error.message}`)

fn main() -> Result[None, Error]:
    let text = ''
    for _ in 0..100:
        text := `{text}to be, or not to be, that is the question, `
    let small = gzip.compress(encoding.utf8(text))
    print(text.len() > 10 * small.len())
    print((try gzip.decompress(small)).len() == text.len())

    # A few bytes can become very many, so there is a limit.
    show(gzip.decompress(small, limit=1000))
    show(gzip.decompress(encoding.utf8('This is only a text.')))

    # A compressed file is an open file like the others.
    let folder = try fs.temp_dir()
    let path = `{folder}/access.log.gz`
    let log = try gzip.create(path)
    try log.write_line('GET /')
    try log.write_line('GET /about')
    try log.close()
    let again = try gzip.open(path)
    print(try again.read_line())
    print(try again.read_line())
    print(try again.read_line())
    try fs.remove_dir(folder, recursive=true)

    # Pieces, as a server sends them
    let zip = gzip.Compressor(level=9)
    let unzip = gzip.Decompressor()
    for word in ['one ', 'two ', 'three']:
        show(unzip.add(zip.add(encoding.utf8(word))))
    match unzip.finish():
        Ok(_) => print('complete')
        Err(error) => print(error.reason)
    show(unzip.add(zip.finish()))
    match unzip.finish():
        Ok(_) => print('complete')
        Err(error) => print(error.reason)
    return Ok(None)
