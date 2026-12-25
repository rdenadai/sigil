# `std.files.gzip`: Compressed Data

**Status: implemented.**

`std.files.gzip` reads and writes the format of `.gz` files, which logs, data files, and web services
use.

```sigil
import std.files.gzip as gzip

fn main() -> Result[None, Error]:
    let log = try gzip.create('access.log.gz')
    try log.write_line('GET /')
    try log.close()

    let again = try gzip.open('access.log.gz')
    print(try again.read_line())        # GET /
    return Ok(None)
```

Run [`31-gzip.sl`](../../../examples/02-intermediate/31-gzip.sl) for a complete program.

A program with this module needs the zlib library of the system; see
[Install](../../getting-started.md#install). Other programs do not.

## Bytes in memory

```text
fn compress(data: list[byte], level: int32 = 6) -> list[byte]
fn decompress(data: list[byte], limit: int64 = 100000000) -> Result[list[byte], GzipError]
```

- `level` goes from 1, the fastest, to 9, the smallest. Another number stops the program.
- `compress` writes no time and no name, so the same data gives the same bytes.
- **A few kilobytes can become gigabytes.** So more than `limit` bytes are an error, which is
  100 MB unless the program gives another number.

[`encoding.utf8`](../formats/encoding.md#text-and-bytes) turns a text into bytes, and `encoding.from_utf8`
turns them back.

## Files

```text
fn open(path: string) -> Result[File, IoError]
fn create(path: string, level: int32 = 6) -> Result[File, IoError]
```

The [`File`](io.md) is like every other one: `read_line`, `lines`, `read`, and `read_text` give
what the file has inside, and what `write` and `write_line` take is compressed. A function that
takes a `File` needs no change, and the whole file is never in memory. So there is no limit
here; `read_text` and `read_bytes` read all of it.

- **A file from `create` is complete only after `close`.** `close` also says whether the disk took
  everything.
- `seek`, `position`, `size`, `truncate`, and `sync` are errors.
- Damaged data, and data without its end, is an `IoError` with the reason `InvalidData`. The program
  has read what comes before it by then.

## Data that arrives in pieces

For the network, where the pieces come from [`net.read`](../network/net.md):

```sigil
let unzip = gzip.Decompressor()
loop true:
    let piece = try await net.read(stream, 65536)
    if piece is None:
        break
    let plain = try unzip.add(piece)     # what can be read so far, maybe nothing
try unzip.finish()                       # an error if the end is missing
```

`Decompressor(limit=100000000)` reads the pieces. `add` gives what can be read so far, and `finish`
says whether the data had its end:

```text
fn add(data: list[byte]) -> Result[list[byte], GzipError]
fn finish() -> Result[None, GzipError]
```

`Compressor(level=6)` writes them. `add` gives the bytes that are ready, which are often none, and
`finish` the rest:

```text
fn add(data: list[byte]) -> list[byte]
fn finish() -> list[byte]
```

They do not wait, so [async code](../../04-expert/02-async.md) can use them. The limit counts all the
pieces of one `Decompressor`. After an error, it gives the same error again. After `finish`, a
`Compressor` can begin another text.

## The format

Several gzip texts one after another are one text, as the program `gzip` reads them, and zeros after
the end are skipped. The checksum is always checked.

A `GzipError` has a `message` and a `reason`:

| `GzipReason` | Meaning |
|---|---|
| `Damaged` | the data is not in the format, the checksum is wrong, or something else follows the end |
| `Incomplete` | the end of the data is missing |
| `TooLarge` | the data has more bytes inside than the limit |

[Standard library](../README.md)

Designed in: [SEP-076: Gzip](../../../proposals/076-gzip.md).
