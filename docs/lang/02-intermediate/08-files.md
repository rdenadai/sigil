# Files

**Status: implemented.** Linux is tested, macOS is best effort, and Windows is
not supported yet. See
[SEP-056](../../proposals/056-files-and-io-buffers.md).

`std.files.fs` reads and writes files:

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn main() -> Result[None, IoError]:
    try fs.write_text('notes.txt', 'milk\nbread\n')
    for line in try fs.read_lines('notes.txt'):
        print(line)
    return Ok(None)
```

Run [`22-files.sl`](../../examples/02-intermediate/22-files.sl),
[`22b-open-files.sl`](../../examples/02-intermediate/22b-open-files.sl), and
[`22c-paths-and-names.sl`](../../examples/02-intermediate/22c-paths-and-names.sl)
for complete programs.

## Whole files

`fs.read_text` gives the whole file as one string, and `fs.read_bytes` as a
`list[byte]`. `fs.write_text` and `fs.write_bytes` replace the content, and
`fs.append_text` adds at the end.

Writing creates a missing file, but not a missing directory. Text is UTF-8 and
newlines are kept as they are. Reading text that is not UTF-8 is an error. To
read it anyway, use `encoding.from_utf8_lossy(try fs.read_bytes(path))` of
[`std.formats.encoding`](../std/formats/encoding.md), which replaces the bad bytes.

Pass `atomic=true` to `write_text` or `write_bytes` for a file that other
programs read, or that must survive a crash. The new content is written beside
the file and then takes its name in one step, so nobody sees half of it.

## Open files

Open a file to read or write it in pieces. Each purpose has its own call:
`fs.open` reads, `fs.create` writes a new file or empties an existing one,
`fs.create_new` refuses an existing one, `fs.append` writes at the end, and
`fs.edit` reads and writes. All return a [`File`](../std/files/io.md#file).

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn save(path: string, rows: list[string]) -> Result[None, IoError]:
    let file = try fs.create(path)
    for row in rows:
        try file.write_line(row)
    return file.close()
```

A file closes itself when nothing refers to it any more. A file that you
[ignore with `let _`](../01-basics/02-bindings.md#ignore-a-value) closes at once. Call `close()` to know
that the last bytes were written: writes are buffered, so a full disk can show
up only then.

This loop reads a file of any size. `read_line` gives `None` at the end:

```sigil
import std.files.fs as fs
from std.files.io import IoError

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

`file.lines()` gives the lines to a `for` loop or a lazy pipeline. A failure inside
one is a `PipelineError` and not an `IoError`, so the function returns `Error`, which
stands for both:

```sigil
import std.files.fs as fs

fn longest(path: string) -> Result[int64, Error]:
    let file = try fs.open(path)
    let size: int64 = 0
    for line in file.lines():
        size := max(size, len(line))
    return Ok(size)
```

For a file that is not text, `read_exact(count)` gives the next `count` bytes, or an error when there
are fewer. [`std.formats.binary`](../std/formats/binary.md) takes numbers and text out of them.

## Buffers and standard streams

`io.buffer(text='')` from `std.files.io` is a file in memory. It has the same methods
to read and write, and `text()`, `bytes()`, `size()`, and `clear()` for all its
content. `len(buffer)` is its size in bytes, like `size()`. `io.stdin()`,
`io.stdout()`, and `io.stderr()` are files too. They share their buffers with
`input()` and `print`.

`Reader` and `Writer` are protocols that all of them satisfy. Write a function
for a `Writer`, and a test can pass a buffer:

```sigil
import std.files.io as io
from std.files.io import IoError, Writer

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

## Reading standard input

Three calls read one line of standard input:

| Call | Use in | A line | Empty line | End of input | Read failure | Bytes that are not UTF-8 |
|---|---|---|---|---|---|---|
| `input()` | synchronous code | `string` | `''` | `''` | `''` | become `U+FFFD` |
| `io.stdin().read_line()` | synchronous code | `Ok(line)` | `Ok('')` | `Ok(None)` | `Err` | `Err` with the reason `InvalidData`; the line is skipped |
| `await io.read_line()` | `async fn` | `Ok(line)` | `Ok('')` | `Ok(None)` | `Err` with the reason `Other` | become `U+FFFD` |

All three remove the line ending, `\n` or `\r\n`, and return a last line that
has no line ending. Every call after the end of input gives the end again.
`input()` returns `''` for an empty line, for the end of input, and for a
failure alike, so it suits short interactive programs. Use
`io.stdin().read_line()` when the input can end, as from a pipe or a file:

```sigil
import std.files.io as io
from std.files.io import IoError

fn main() -> Result[None, IoError]:
    let count = 0
    loop:
        let line = try io.stdin().read_line()
        if line is None:
            break
        count += 1
    print(`{count} lines`)
    return Ok(None)
```

`input()` and `io.stdin()` read through one buffer, so a synchronous program
can mix them: each line goes to one call, in order. `io.read_line()` has a
buffer of its own. A background thread reads standard input for it in large
pieces, so that Tasks can wait for lines while others run. Each buffer takes
more bytes than the line it returns, and the other buffer never sees them.
With input from a pipe or a file, a program that reads a line with `input()`
and then awaits `io.read_line()` usually gets `None`: `input()` had already
taken the rest. So a program reads standard input with one family only:
`input()` and `io.stdin()` in synchronous programs, `io.read_line()` in async
ones.

Inside an `async fn`, the compiler rejects `input()` and the reading methods
of `io.stdin()`, such as `read_line()`; calling `io.stdin()` alone is allowed.
It does not check the rest of an async program: a global set with `input()`
runs before `async main`. Keeping to one family is up to the program.

## Directories and information

This program makes a tree of folders, finds a file in it, and removes the tree:

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn main() -> Result[None, IoError]:
    let root = try fs.temp_dir()
    try fs.make_dir(`{root}/notes/2026`, parents=true)
    try fs.write_text(`{root}/notes/2026/today.md`, 'milk\n')
    for path in try fs.glob(`{root}/**/*.md`):
        let info = try fs.info(path)
        print(`{info.kind} of {info.size} bytes`)
    try fs.remove_dir(root, recursive=true)
    print(fs.exists(root))
    return Ok(None)
```

This prints `file of 5 bytes` and `false`. `fs.list_dir` gives the names in one
directory, and `fs.walk` the path of everything below it. `fs.copy`, `fs.rename`,
and `fs.remove` work on files. [`std.files.fs`](../std/files/fs.md) has the full list, and the
[patterns](../std/files/fs.md#patterns-of-glob) that `glob` takes.

## Paths

`std.files.path` works on the text of a path and never looks at the disk:

```sigil
import std.files.path as path

fn main() -> None:
    let report = path.join('data', 'report.tar.gz')
    print(path.name(report))
    print(path.with_extension(report, '.zip'))
    print(path.relative('/data/in/a.csv', '/data/out') ?? 'unknown')
```

This prints `report.tar.gz`, `data/report.tar.zip`, and `../in/a.csv`.

[`std.files.path`](../std/files/path.md) lists the other functions, with an example of each.

## Errors

Every call but `exists`, `is_file`, and `is_dir` returns a `Result` with an
`IoError`. Use `try` to pass the error on, or look at its `reason`, a value of the enum
`IoReason`:

```sigil
import std.files.fs as fs
from std.files.io import IoError, IoReason

fn load(path: string) -> Result[string, IoError]:
    let text = fs.read_text(path)
    return match text:
        Err(IoError { reason: IoReason.NotFound }) => Ok('')
        _ => text

fn main() -> Result[None, IoError]:
    print((try load('missing.txt')).len())
    print((try load('/')).len())
    return Ok(None)
```

A missing file counts as an empty one, so this prints `0`. The second call fails
for another reason, and `main` passes it on:

```text
io error [IsDirectory]: read_text '/': Is a directory
```

When `main` returns the error, the program exits with status 1. `NotFound`,
`AlreadyExists`, and `PermissionDenied` are the reasons you will meet most;
[`std.files.fs`](../std/files/fs.md#errors) lists them all.

A `match` on the reason can tell the user what to do:

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn advice(error: IoError) -> string:
    return match error.reason:
        NotFound => 'check the name'
        PermissionDenied => 'ask for access'
        Other { errno } => `the system says {errno}`
        _ => error.message

fn main() -> None:
    match fs.read_text('missing.txt'):
        Ok(text) => print(text)
        Err(error) => print(advice(error))
```

This prints `check the name`. `Other` is a failure of the system that has no name in
`IoReason`; its `errno` is the number that the system gives it. End the `match` with `_`. A
later version of Sigil can add a reason, and a `match` that names every one then stops
compiling until you handle the new one.

`fs.exists`, `fs.is_file`, and `fs.is_dir` give a `bool`. `false` means that the path is not
there, or that your program cannot see it, for example in a folder that belongs to another
user. When the difference matters, `fs.info(path)` gives the reason.

Do not test with `fs.exists` first to avoid an error: another program can
change the file in between. Make the call and check the reason.

## Async code

Files stop the whole thread, so `async fn` cannot use them. The compiler
reports the call. Async code awaits `io.read_text(path)`,
`io.write_text(path, text)`, `io.read_bytes(path)`, and `io.write_bytes(path, data)` instead,
which read and write whole files while other Tasks run; see [Async](../04-expert/02-async.md). A `Buffer` works
everywhere, but not through a `Reader` or `Writer` in async code. `std.files.path` and
`fs.current_dir` work everywhere too.

[Previous: Match](07-match.md) | [Intermediate](README.md) | Next: [Testing](09-testing.md)

Designed in: [SEP-056: Files, Paths, and I/O Buffers](../../proposals/056-files-and-io-buffers.md), [SEP-061: Errors of the Standard Library](../../proposals/061-errors-of-the-standard-library.md).
