# `std.io`: Streams and Async I/O

**Status: implemented.** Linux is tested, macOS is best effort, and Windows is
not supported yet.

`std.io` has open files, buffers in memory, and the standard streams, and what
async code needs to wait. Learn it in
[Files](../02-intermediate/08-files.md#open-files) and
[Async and Await](../04-expert/02-async.md#waiting-with-stdio).

```sigil
import std.io as io
from std.io import IoError

fn main() -> Result[None, IoError]:
    let draft = io.buffer('one\n')
    try draft.write_line('two')
    for line in (try draft.text()).trim().split('\n'):
        print(line)
    print(len(draft))
    return io.stdout().write('done\n')
```

This prints `one`, `two`, `8`, and `done`. More programs:
[`22b-open-files.sl`](../../examples/02-intermediate/22b-open-files.sl) and
[`21c-async-files.sl`](../../examples/04-expert/21c-async-files.sl).

## Streams

```text
fn stdin() -> File
fn stdout() -> File
fn stderr() -> File
fn buffer(text: string = '') -> Buffer
```

`Buffer.default()` is an empty buffer too, for generic code that asks for
[`Default`](../03-advanced/02-protocols.md#values-that-a-type-creates).

`stdin` and `stdout` share their buffers with `input()` and `print`. A program
reads standard input in one of three ways; see
[Reading standard input](../02-intermediate/08-files.md#reading-standard-input).

## `File`

An open file, from [`std.fs`](fs.md#open-files) or a standard stream.

```text
fn read(count: int32) -> Result[Option[list[byte]], IoError]
fn read_line() -> Result[Option[string], IoError]
fn read_text() -> Result[string, IoError]
fn read_bytes() -> Result[list[byte], IoError]
fn lines() -> Iterator[string]
fn write(text: string) -> Result[None, IoError]
fn write_line(text: string) -> Result[None, IoError]
fn write_bytes(data: list[byte]) -> Result[None, IoError]
fn flush() -> Result[None, IoError]
fn sync() -> Result[None, IoError]
fn position() -> Result[int64, IoError]
fn seek(position: int64) -> Result[None, IoError]
fn size() -> Result[int64, IoError]
fn truncate(size: int64) -> Result[None, IoError]
fn close() -> Result[None, IoError]
fn is_terminal() -> bool
```

- `read` and `read_line` give `None` at the end of the file. `read_text` and
  `read_bytes` give everything that is left.
- `lines` feeds a `for` loop or a [lazy pipeline](../04-expert/07-iterators.md).
  Its failures are a `PipelineError`.
- `flush` hands the written bytes to the system, and `sync` to the disk.
- Positions and sizes count bytes from the beginning.
- `close` writes what is left. A file also closes itself when nothing refers to
  it, but then a failed write goes unseen. With
  [`affine let`](../04-expert/13-linear-and-affine.md) the compiler rejects a use
  after `close`.
- `is_terminal` is true for a terminal, and false for files, pipes, and closed
  files.

All but `is_terminal` stop the thread, so `async` code cannot call them.

## `Buffer`

A file in memory. It has `read`, `read_line`, `read_text`, `read_bytes`, `lines`,
`write`, `write_line`, `write_bytes`, and `flush` with the signatures above, and:

```text
fn text() -> Result[string, IoError]
fn bytes() -> list[byte]
fn size() -> int64
fn len() -> int64
fn clear() -> None
```

`text` and `bytes` give the whole content, also what was read before. `size`,
`len`, and the built-in `len(buffer)` count bytes. A `Buffer` works in `async`
code, but not through a `Reader` or `Writer`.

## `Reader` and `Writer`

Protocols that `File` and `Buffer` satisfy, for functions that take either:

| Protocol | Methods |
|---|---|
| `Reader` | `read`, `read_line`, `read_text` |
| `Writer` | `write`, `write_bytes`, `flush` |

## Async functions

```text
async fn sleep(milliseconds: int64) -> Result[None, IoError]
async fn read_line() -> Result[Option[string], IoError]
async fn read_file(path: string) -> Result[list[byte], IoError]
async fn write_file(path: string, data: list[byte]) -> Result[None, IoError]
```

- `sleep` gives `invalid_argument` for a negative duration. `sleep(0)` lets the
  other ready Tasks run first. [`time.sleep`](time.md#waiting) takes a `Duration`
  instead of a number, and needs no `try`.
- `read_line` gives `None` at the end of the input. Tasks that wait at the same
  time get one line each, in order. A line that a cancelled Task was waiting for
  goes to the next reader; one that had already arrived is lost with the Task.
- `read_file` and `write_file` accept regular files only: a directory is
  `is_directory`, and a pipe or a device is `invalid_argument`.
- `write_file` creates the file or replaces its content. It copies `data` when it
  starts, so later changes to the list do not reach the file. A cancelled write
  can leave part of the file written.

## Text and bytes

```text
fn encode_utf8(text: string) -> list[byte]
fn decode_utf8(data: list[byte]) -> string
```

`decode_utf8` puts `U+FFFD` in the place of bytes that are not UTF-8.

## `IoError`

A record with `code: string` and `message: string`. The
[codes of `std.fs`](fs.md#errors) are those of this module too.

[Standard library](README.md)

Designed in: [SEP-040: Concurrent Executor and Async I/O](../../proposals/040-concurrent-executor-and-async-io.md), [SEP-056: Files, Paths, and I/O Buffers](../../proposals/056-files-and-io-buffers.md).
