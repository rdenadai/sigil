---
sep: 076
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [serialization, filesystem]
depends-on: [056]
related: [077, 082]
---

# Gzip

> **Status:** implemented. Answers #343.

**Guide:** [`std.files.gzip`](../lang/std/files/gzip.md). **Example:** [`31-gzip.sl`](../examples/02-intermediate/31-gzip.sl).

## Motivation

Logs and data files end in `.gz`, and web services send compressed answers. A Sigil program can
read neither.

## Proposal

A module `std.files.gzip`. Bytes in memory:

```sigil
import std.files.gzip as gzip

fn main() -> Result[None, Error]:
    let small = gzip.compress(data)
    let same = try gzip.decompress(small)
    return Ok(None)
```

And files, which behave like every other open file ([SEP-056](056-files-and-io-buffers.md)):

```sigil
let log = try gzip.open('access.log.gz')
for line in log.lines():
    print(line)

let out = try gzip.create('copy.gz')
try out.write_line('hello')
try out.close()
```

| Function | Result |
|---|---|
| `compress(data, level=6)` | `list[byte]`; `level` goes from 1, the fastest, to 9, the smallest |
| `decompress(data, limit=100_000_000)` | `Result[list[byte], GzipError]` |
| `open(path)` | `Result[File, IoError]`: reads what the file has inside |
| `create(path, level=6)` | `Result[File, IoError]`: compresses what is written |

A program that takes a `File` needs no change: `csv.read_rows` reads a `.csv.gz` line by line,
without the whole file in memory.

### Data that arrives in pieces

For the network, where the pieces come from `net.read`:

```sigil
let unzip = gzip.Decompressor()
...
let plain = try unzip.add(piece)       # what can be read so far, maybe nothing
...
try unzip.finish()                     # an error if the end is missing
```

`gzip.Compressor(level=6)` has the same two methods: `add` gives the bytes that are ready, and
`finish` the rest. They do not wait, so async code can use them.

### Rules

- **The limit.** A few kilobytes can become gigabytes, so `decompress` and
  `Decompressor(limit=...)` stop with an error after 100 MB, unless the program gives another
  number. A file has no limit, because it is never in memory as a whole.
- Several gzip parts one after another are one text, as `gzip` itself reads them, and zeros after
  the end are skipped. Data without any part is `Incomplete`.
- The checksum is always checked. `GzipError` has a `message` and a `reason`: `Damaged`,
  `Incomplete`, or `TooLarge`. With a file, the same failures are an `IoError` that says which it
  was.
- A `File` from `open` or `create` cannot `seek`, `truncate`, `sync`, or tell its `position` or
  `size`. One from `create` is complete only after `close`.
- `compress` writes no time and no name, so the same data gives the same bytes.

## Implementation notes

- zlib of the system, linked only when a program imports the module.
- The `File` of the runtime gets a layer between its buffer and the system: a stream of the C
  library with functions of our own (`fopencookie`, and `funopen` on macOS).
- Tests: `gzip` and Python as the other side, empty and large data, a cut at each byte, a wrong
  checksum, several parts, a bomb, and a cancelled Task; ASan.

## Alternatives considered

- **One module `std.compress`** for all formats. `gzip.compress` says more. Zstandard can be a
  module with the same names.
- **No limit unless asked for.** The safe way should be the short one.
- **A mode for `fs.open`.** The file functions would need zlib in each program.

## Not included

- Archives with several files, such as `.zip` and `.tar`.
- Whether HTTP unpacks an answer by itself. [SEP-082](082-http.md#rules-for-the-wire) decided it: the
  client asks for gzip and unpacks the answer, and the server does not pack by itself.

## Revision history

### Update — 2026-12-28

- Linked gzip to file I/O and the archive and HTTP interfaces that consume compressed
  data.

### Update — 2026-12-30

- Linked the decompression behavior that HTTP shipped.
