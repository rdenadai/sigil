# Files

**Status: partial.** `std.path`, `glob`, atomic writes, links, and temporary
files are planned. See
[SEP-056](../../proposals/056-files-and-io-buffers.md).

`std.fs` reads and writes files:

```sigil
import std.fs as fs
from std.io import IoError

fn main() -> Result[None, IoError]:
    try fs.write_text('notes.txt', 'milk\nbread\n')
    for line in try fs.read_lines('notes.txt'):
        print(line)
    return Ok(None)
```

Run [`22-files.sl`](../../examples/02-intermediate/22-files.sl) and
[`22b-open-files.sl`](../../examples/02-intermediate/22b-open-files.sl) for
complete programs.

## Whole files

| Call | Success |
|---|---|
| `fs.read_text(path)` | `string` |
| `fs.read_bytes(path)` | `list[byte]` |
| `fs.read_lines(path)` | `list[string]`, without line endings |
| `fs.write_text(path, text)`, `fs.write_bytes(path, data)` | `None`; replaces the content |
| `fs.append_text(path, text)` | `None`; adds at the end |

Writing creates a missing file, but not a missing directory. Text is UTF-8 and
newlines are kept as they are. Reading text that is not UTF-8 is an error. To
read it anyway, use `io.decode_utf8(try fs.read_bytes(path))`, which replaces
the bad bytes.

## Open files

Open a file to read or write it in pieces. Each purpose has its own call:

| Call | Use |
|---|---|
| `fs.open(path)` | read an existing file |
| `fs.create(path)` | write a new file, or empty an existing one |
| `fs.create_new(path)` | write a new file; `already_exists` if there is one |
| `fs.append(path)` | write at the end |
| `fs.edit(path)` | read and write an existing file |

```sigil
fn save(path: string, rows: list[string]) -> Result[None, IoError]:
    let file = try fs.create(path)
    for row in rows:
        try file.write_line(row)
    return file.close()
```

A file closes itself when nothing refers to it any more. Call `close()` to know
that the last bytes were written: writes are buffered, so a full disk can show
up only then.

| Method | Success |
|---|---|
| `read(count)` | `Option[list[byte]]`; `None` at the end |
| `read_line()` | `Option[string]`; `None` at the end |
| `read_text()`, `read_bytes()` | everything that is left |
| `lines()` | an `Iterator[string]`, not a `Result` |
| `write(text)`, `write_line(text)`, `write_bytes(data)` | `None` |
| `flush()`, `sync()` | `None`; hands the bytes to the system, or to the disk |
| `position()`, `seek(position)` | the offset in bytes, from the beginning |
| `size()`, `truncate(size)` | the size in bytes |
| `close()` | `None` |

This loop reads a file of any size:

```sigil
fn count(path: string) -> Result[int32, IoError]:
    let file = try fs.open(path)
    let total = 0
    loop:
        let line = try file.read_line()
        if line is None:
            break
        total += 1
    return Ok(total)
```

`file.lines()` feeds lazy pipelines. A failure inside one is a `PipelineError`,
so a `for` loop over it belongs in a function that returns
`Result[_, PipelineError]`. Open the file
outside it, with `from std.fs import File` for the type:

```sigil
fn longest(file: File) -> Result[int32, PipelineError]:
    let size = 0
    for line in file.lines():
        size := len(line) > size ? len(line) : size
    return Ok(size)
```

## Buffers and standard streams

`io.buffer(text='')` from `std.io` is a file in memory. It has the same methods
to read and write, and `text()`, `bytes()`, `size()`, and `clear()` for all its
content. `io.stdin()`, `io.stdout()`, and `io.stderr()` are files too. They
share their buffers with `input()` and `print`.

`Reader` and `Writer` are protocols that all of them satisfy. Write a function
for a `Writer`, and a test can pass a buffer:

```sigil
import std.io as io
from std.io import IoError, Writer

fn report(out: Writer, rows: list[string]) -> Result[None, IoError]:
    for row in rows:
        try out.write(`- {row}\n`)
    return out.flush()

fn main() -> Result[None, IoError]:
    let out = io.buffer()
    try report(out, ['milk'])
    print(try out.text())
    return report(io.stdout(), ['milk'])
```

## Directories and information

| Call | Success |
|---|---|
| `fs.exists(path)`, `fs.is_file(path)`, `fs.is_dir(path)` | a plain `bool`, not a `Result` |
| `fs.info(path, follow=true)` | `FileInfo` with `kind`, `size`, `modified_ms`, and `mode` |
| `fs.list_dir(path)` | the names, sorted |
| `fs.make_dir(path, parents=false)` | `None` |
| `fs.rename(source, target)` | `None`; replaces an existing file |
| `fs.remove(path)` | `None`; a file or a link |
| `fs.remove_dir(path, recursive=false)` | `None` |

`kind` is `'file'`, `'directory'`, `'link'`, or `'other'`. `fs.info` describes
the target of a link, unless you pass `follow=false`.

`fs.make_dir(path, parents=true)` creates the missing parents and accepts a
directory that exists. `fs.remove_dir(path, recursive=true)` deletes everything
below the path. It removes links without following them, and refuses the root
directory and paths that end in `.` or `..`.

## Errors

Every call but the three checks returns a `Result` with an `IoError`. Use `try`
to pass the error on, or look at its `code`:

```sigil
fn load(path: string) -> Result[string, IoError]:
    let text = fs.read_text(path)
    match text:
        Err(error) => print(error.message)
        _ => print('loaded')
    return text
```

| Code | Meaning |
|---|---|
| `not_found` | no such file or directory |
| `already_exists` | the name is taken |
| `permission_denied` | the system refused |
| `is_directory`, `not_directory` | the wrong kind of path |
| `not_empty` | the directory has entries |
| `no_space` | the disk or the quota is full |
| `invalid_data` | text or a name that is not UTF-8 |
| `invalid_argument` | an empty path, or one with a NUL character |
| `closed` | the file was closed before |
| `io_failure` | any other failure |

When `main` returns the error, the program prints
`io error [code]: message` and exits with status 1.

Do not test with `fs.exists` first to avoid an error: another program can
change the file in between. Make the call and check the code.

## Async code

Files stop the whole thread, so `async fn` cannot use them. The compiler
reports the call. Async functions for files are planned. A `Buffer` works
everywhere, but not through a `Reader` or `Writer` in async code.
