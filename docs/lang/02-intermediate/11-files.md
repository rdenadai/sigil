# Files

**Status: implemented.** Linux is tested, macOS is best effort, and Windows is
not supported yet. See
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

Run [`22-files.sl`](../../examples/02-intermediate/22-files.sl),
[`22b-open-files.sl`](../../examples/02-intermediate/22b-open-files.sl), and
[`22c-paths-and-names.sl`](../../examples/02-intermediate/22c-paths-and-names.sl)
for complete programs.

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

Pass `atomic=true` to `write_text` or `write_bytes` for a file that other
programs read, or that must survive a crash. The new content is written beside
the file and then takes its name in one step, so nobody sees half of it.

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
| `is_terminal()` | a plain `bool`: true for a terminal, false for files, pipes, and closed files |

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
fn longest(file: File) -> Result[int64, PipelineError]:
    let size: int64 = 0
    for line in file.lines():
        size := len(line) > size ? len(line) : size
    return Ok(size)
```

## Buffers and standard streams

`io.buffer(text='')` from `std.io` is a file in memory. It has the same methods
to read and write, and `text()`, `bytes()`, `size()`, and `clear()` for all its
content. `len(buffer)` is its size in bytes, like `size()`. `io.stdin()`,
`io.stdout()`, and `io.stderr()` are files too. They share their buffers with
`input()` and `print`.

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

## Reading standard input

Three calls read one line of standard input:

| Call | Use in | A line | Empty line | End of input | Read failure | Bytes that are not UTF-8 |
|---|---|---|---|---|---|---|
| `input()` | synchronous code | `string` | `''` | `''` | `''` | become `U+FFFD` |
| `io.stdin().read_line()` | synchronous code | `Ok(line)` | `Ok('')` | `Ok(None)` | `Err` | `Err` with code `invalid_data`; the line is skipped |
| `await io.read_line()` | `async fn` | `Ok(line)` | `Ok('')` | `Ok(None)` | `Err` with code `io_failure` | become `U+FFFD` |

All three remove the line ending, `\n` or `\r\n`, and return a last line that
has no line ending. Every call after the end of input gives the end again.
`input()` returns `''` for an empty line, for the end of input, and for a
failure alike, so it suits short interactive programs. Use
`io.stdin().read_line()` when the input can end, as from a pipe or a file:

```sigil
import std.io as io
from std.io import IoError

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

| Call | Success |
|---|---|
| `fs.exists(path)`, `fs.is_file(path)`, `fs.is_dir(path)` | a plain `bool`, not a `Result` |
| `fs.info(path, follow=true)` | `FileInfo` with `kind`, `size`, `modified_ms`, and `mode` |
| `fs.list_dir(path)` | the names, sorted |
| `fs.walk(path)` | the path of everything below, sorted |
| `fs.glob(pattern)` | the paths that match, sorted |
| `fs.make_dir(path, parents=false)` | `None` |
| `fs.copy(source, target)` | `None`; content and permissions of one file; a target of another owner keeps its permissions |
| `fs.rename(source, target)` | `None`; replaces an existing file |
| `fs.remove(path)` | `None`; a file or a link |
| `fs.remove_dir(path, recursive=false)` | `None` |
| `fs.make_link(target, path)` | `None`; makes a symbolic link at `path` |
| `fs.read_link(path)` | the target of a symbolic link |
| `fs.set_mode(path, mode)` | `None`; permission bits such as `0o644` |
| `fs.current_dir()` | the directory where the program runs |
| `fs.temp_dir()` | a new private directory, which you remove |
| `fs.temp_file()` | a `File` to write and read, which disappears when closed |

`kind` is `'file'`, `'directory'`, `'link'`, or `'other'`. `fs.info` describes
the target of a link, unless you pass `follow=false`.

`fs.make_dir(path, parents=true)` creates the missing parents and accepts a
directory that exists. `fs.remove_dir(path, recursive=true)` deletes everything
below the path. It removes links without following them, and refuses the root
directory and paths that end in `.` or `..`.

`fs.glob` matches each part of a pattern with the names in one directory:

| Pattern | Matches |
|---|---|
| `*` | any text in a name, also none |
| `?` | one character |
| `[abc]`, `[a-z]`, `[!abc]` | one of the characters, or none of them |
| `**` as a whole part | any number of directories |

`src/**/*.sl` finds the `.sl` files of `src` and below. Names that start with
`.` match only a part that starts with `.` too. A pattern that ends in `/`
finds directories. Put a special character in brackets to match it: `[*]`.
Neither `**` nor `fs.walk` enters directories through links.

## Paths

`std.path` works on the text of a path and never looks at the disk:

```sigil
import std.path as path

fn main() -> None:
    let report = path.join('data', 'report.tar.gz')
    print(path.name(report))
    print(path.with_extension(report, '.zip'))
    print(path.relative('/data/in/a.csv', '/data/out') ?? 'unknown')
```

This prints `report.tar.gz`, `data/report.tar.zip`, and `../in/a.csv`.

| Call | Value |
|---|---|
| `path.join(first, second)`, `path.join_all(parts)` | one path; an absolute part drops what comes before it |
| `path.parts(path)` | the names, with `/` first in an absolute path |
| `path.parent('a/b.txt')` | `'a'`; `'.'` when there is none |
| `path.name('a/b.txt')` | `'b.txt'` |
| `path.stem('a/b.txt')`, `path.extension('a/b.txt')` | `'b'` and `'.txt'` |
| `path.with_extension('a/b.txt', '.md')` | `'a/b.md'`; `'md'` gets its dot too |
| `path.normalize('a/./b/../c')` | `'a/c'` |
| `path.relative(path, base)` | an `Option`, the way from `base` to `path` |
| `path.matches(name, pattern)` | whether one name fits one part of a `glob` pattern |
| `path.is_absolute(path)` | `bool` |
| `path.absolute(path)` | a `Result`, because it reads the current directory |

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
reports the call. Async code awaits `io.read_file(path)` and
`io.write_file(path, data)` instead, which read and write whole files as bytes
while other Tasks run; see [Async](../04-expert/02-async.md). A `Buffer` works
everywhere, but not through a `Reader` or `Writer` in async code. `std.path` and
`fs.current_dir` work everywhere too.

[Previous: Packages](10-packages.md) | [Intermediate](README.md) | Next: [Program arguments](12-program-arguments.md)

Designed in: [SEP-056: Files, Paths, and I/O Buffers](../../proposals/056-files-and-io-buffers.md).
