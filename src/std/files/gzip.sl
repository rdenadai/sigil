module std.files.gzip

from std.files.io import File, IoError

export enum GzipReason:
    Damaged
    Incomplete
    TooLarge

export record GzipError:
    reason: GzipReason
    message: string

# `level` goes from 1, the fastest, to 9, the smallest. The same data gives the same bytes.
export fn compress(data: list[byte], level: int32 = 6) -> list[byte]:
    requires 1 <= level <= 9
    return pack(stream_new(), data, true, level)

# A few bytes can become very many, so more than `limit` bytes are an error.
export fn decompress(data: list[byte], limit: int64 = 100000000) -> Result[list[byte], GzipError]:
    requires limit >= 0
    let unzip = Decompressor(limit)
    let plain = try unzip.add(data)
    try unzip.finish()
    return Ok(plain)

# Compresses data that arrives in pieces.
export class Compressor:
    level: int32
    stream: Stream = stream_new()

    fn new(level: int32 = 6):
        requires 1 <= level <= 9
        self.level = level

    # The bytes that are ready, which can be none.
    pub fn add(self, data: list[byte]) -> list[byte]:
        return pack(self.stream, data, false, self.level)

    # The rest of the bytes. After it, `add` starts another text.
    pub fn finish(self) -> list[byte]:
        return pack(self.stream, [], true, self.level)

# Reads compressed data that arrives in pieces. After an error, it gives the same error again.
export class Decompressor:
    limit: int64
    stream: Stream = stream_new()

    fn new(limit: int64 = 100000000):
        requires limit >= 0
        self.limit = limit

    # What can be read so far, which can be nothing.
    pub fn add(self, data: list[byte]) -> Result[list[byte], GzipError]:
        let plain = unpack(self.stream, data, self.limit)
        try self.check(false)
        return Ok(plain)

    # An error when the end is missing.
    pub fn finish(self) -> Result[None, GzipError]:
        return self.check(true)

    fn check(self, ended: bool) -> Result[None, GzipError]:
        return match problem(self.stream, ended):
            0 => failed(GzipReason.Damaged, 'the data is damaged, or it is not in the gzip format')
            1 => failed(GzipReason.Incomplete, 'the end of the data is missing')
            2 => failed(GzipReason.TooLarge, `the data has more than {self.limit} bytes inside`)
            _ => Ok(None)

fn failed(reason: GzipReason, message: string) -> Result[None, GzipError]:
    return Err(GzipError { reason: reason, message: message })

# A file whose reads give what the compressed file has inside
export fn open(path: string) -> Result[File, IoError]:
    return layered(path, 0, -1)

# A file that compresses what is written. It is complete only after `close`.
export fn create(path: string, level: int32 = 6) -> Result[File, IoError]:
    requires 1 <= level <= 9
    return layered(path, 1, level)

# `how` is one of the ways that std.files.fs opens a file, and level -1 reads.
fn layered(path: string, how: int32, level: int32) -> Result[File, IoError]:
    let source = try open_file(path, how)
    layer(source, level)
    return Ok(File(source))
