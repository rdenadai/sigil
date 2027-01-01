---
sep: 056
status: implemented
proposed: 2026-12-19
approved: 2026-12-19
implemented: 2026-12-20
superseded-by:
categories: [filesystem, system]
depends-on: [018, 040]
related: [028, 061, 085]
---
# Files, Paths, and I/O Buffers

> **Status:** implemented on Linux. macOS is best effort, and Windows waits for
> SEP-040.

**Guide:** [Files](../lang/02-intermediate/08-files.md), [`std.files.fs`](../lang/std/files/fs.md), [`std.files.path`](../lang/std/files/path.md), [`std.files.io`](../lang/std/files/io.md). **Example:** [`22-files.sl`](../examples/02-intermediate/22-files.sl), [`22b-open-files.sl`](../examples/02-intermediate/22b-open-files.sl), [`22c-paths-and-names.sl`](../examples/02-intermediate/22c-paths-and-names.sl).

## Motivation

A Sigil program cannot read or write a file. SEP-040 has functions for whole
files in async code, but a script that reads a configuration file
should not need an async `main`. Programs also need open files, directories,
path handling, and a buffer in memory that behaves like a file.

The API is direct, in the spirit of Python: one call for the common case, and
an open `File` for the rest. It is not a copy of Python. There are no mode
strings, files close by themselves, and errors are `Result` values.

## Overview

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn main() -> Result[None, IoError]:
    let text = try fs.read_text('notes.txt')
    try fs.write_text('copy.txt', text)

    for line in try fs.read_lines('notes.txt'):
        print(line)

    let log = try fs.append('app.log')
    try log.write_line('started')
    try log.close()
    return Ok(None)
```

| Module | Contents | Status before this SEP |
|---|---|---|
| `std.files.fs` | whole-file functions, `File`, directories, file information | new |
| `std.files.path` | pure functions on path text | new |
| `std.files.io` | gains `Reader`, `Writer`, `Buffer`, and the standard streams | had `sleep`, `read_line`, UTF-8 helpers, `IoError` |

Every failure is an `IoError` from `std.files.io` ([SEP-040](040-concurrent-executor-and-async-io.md)).

## Blocking and async code

The functions of `std.files.fs`, the methods of `File`, and the standard streams
block the calling thread. They carry the compiler-owned `Blocking` effect
([SEP-022](022-effects.md)), like `input()`:

- synchronous code calls them with no annotation;
- an `async fn` that reaches one of them is a check error, whose help names
  `io.read_text` and `io.write_text`.

`std.files.path`, `fs.current_dir`, and the UTF-8 helpers do not block and work
everywhere.

The async functions stay whole-file only: `read_bytes`, `read_text`,
`write_bytes`, and `write_text` of `std.files.io` (SEP-040). An async `File` is outside this SEP.

## `std.files.fs`: whole files

| Call | Result |
|---|---|
| `fs.read_text(path)` | `Result[string, IoError]` |
| `fs.read_bytes(path)` | `Result[list[byte], IoError]` |
| `fs.read_lines(path)` | `Result[list[string], IoError]` |
| `fs.write_text(path, text, atomic=false)` | `Result[None, IoError]` |
| `fs.write_bytes(path, data, atomic=false)` | `Result[None, IoError]` |
| `fs.append_text(path, text)` | `Result[None, IoError]` |

Writing creates the file or replaces its content. With `atomic=true` the
content goes to a temporary file in the same directory, is synced, and then
takes the name of the target in one step. A reader sees the old content or the
new one, never half of it. The permissions of an existing target are kept, and
its owner and group too when the system allows it; only root can give a file
to another user. When the owner or the group cannot be kept, the bits that
would go to the wrong one are dropped: set-user-ID, or set-group-ID and the
group bits. If the target is a symbolic link, the
file it points to is replaced, not the link; a link to nothing is `NotFound`.
Only a regular file can be replaced this way: a pipe or a device is
`InvalidArgument`. A program killed while it writes can leave the temporary
file, whose name starts with `.sigil-`.

### Text

- Text is UTF-8. Invalid UTF-8 is `Err` with the reason `InvalidData`, unlike
  `input()`, which replaces it: reading a file, changing it, and writing it
  back must not damage it silently. For a lenient read, pass the result of
  `fs.read_bytes` to `encoding.from_utf8_lossy` ([SEP-062](062-binary-and-text-encodings.md)).
- Newlines are never translated. `write_text` writes exactly the text given.
- `read_lines` splits at `\n` and drops a `\r` before it.
  A final line without a newline counts. An empty file has no lines.
- A byte order mark is ordinary content.

## `std.files.fs`: open files

| Call | Opens | When the file exists | When it does not |
|---|---|---|---|
| `fs.open(path)` | to read | starts at the beginning | `NotFound` |
| `fs.create(path)` | to write | empties it | creates it |
| `fs.create_new(path)` | to write | `AlreadyExists` | creates it |
| `fs.append(path)` | to write at the end | keeps it | creates it |
| `fs.edit(path)` | to read and write | keeps it, starts at the beginning | `NotFound` |

Each returns `Result[File, IoError]`. A function per purpose replaces mode
strings: a typo is a check error, and the call says what it does.

| Method of `File` | Result |
|---|---|
| `read(count: int32)` | `Result[Option[list[byte]], IoError]`: `count` bytes, fewer only before the end, and `None` at the end |
| `read_line()` | `Result[Option[string], IoError]`, `None` at the end |
| `read_text()` | `Result[string, IoError]`, everything that is left |
| `read_bytes()` | `Result[list[byte], IoError]`, everything that is left |
| `read_exact(count: int64)` | `Result[list[byte], IoError]`, all of `count` bytes, or `InvalidData` when there are fewer ([SEP-085](085-binary-data.md)) |
| `lines()` | `Iterator[string]`, one line at a time |
| `write(text: string)` | `Result[None, IoError]` |
| `write_line(text: string)` | `Result[None, IoError]`, the text and `\n` |
| `write_bytes(data: list[byte])` | `Result[None, IoError]` |
| `flush()` | `Result[None, IoError]`, hands buffered bytes to the system |
| `sync()` | `Result[None, IoError]`, flushes and waits for the device |
| `position()` | `Result[int64, IoError]` |
| `seek(position: int64)` | `Result[None, IoError]`, from the beginning |
| `size()` | `Result[int64, IoError]`, buffered writes included |
| `truncate(size: int64)` | `Result[None, IoError]` |
| `close()` | `Result[None, IoError]` |

A count of 0 gives an empty list, and a negative count is `InvalidArgument`.
Unlike `net.read`, `read` waits for the whole count on a pipe or a terminal. A
method that the file was not opened for, such as `write` after `fs.open`, is
an `Err` with the reason `InvalidArgument`.

`seek` takes only an absolute position. The end is `try file.size()`.
Seeking past the end is allowed; a later write fills the gap with zeros.
`seek`, `position`, `size`, `truncate` and `sync` on a pipe or a terminal are
an `Err` with the reason `InvalidArgument`.

### Buffering and closing

A `File` buffers reads and writes. Reads and writes may be mixed in a file
from `fs.edit`: the runtime keeps one position and flushes when the direction
changes.

`File` values are shared, like every class value: a copy names the same file.
When the last copy goes away, the file is flushed and closed. No `with` block
is needed.

```sigil
fn save(path: string, rows: list[string]) -> Result[None, IoError]:
    let file = try fs.create(path)
    for row in rows:
        try file.write_line(row)
    return file.close()
```

An implicit close cannot report an error. Call `close()` when you need to know
that the last bytes were written. A second `close()` returns the result of the
first; any other method returns `Err(Closed)`. After a failed write, the file
may hold any part of the buffered bytes, and `close()` returns that first error
too.

Files still open when the program ends normally are flushed. A program that
dies, by `abort` or a signal, loses buffered writes. Class reference cycles
are not collected, so a file held by one is flushed only at the end.

### Reading a large file line by line

`fs.read_lines` loads the whole file. `file.lines()` does not:

```sigil
fn count(path: string) -> Result[int64, IoError]:
    let file = try fs.open(path)
    let total: int64 = 0
    loop:
        let line = try file.read_line()
        if line is None:
            break
        total += 1
    return Ok(total)
```

`file.lines()` is for lazy pipelines. It is an `Iterator[string]`, so a
failure reaches the program as a `PipelineError`
([SEP-028](028-iterator-values-and-consumption.md)) with the code `closed`,
`invalid_data` or `io_failure`. Its message does not name the file. A `for`
loop over it needs a function that returns `Result[_, PipelineError]` or
`Result[_, Error]`. Use `read_line` where the function returns `IoError`.

## `std.files.fs`: directories and names

| Call | Result |
|---|---|
| `fs.exists(path)`, `fs.is_file(path)`, `fs.is_dir(path)` | `bool`; false when the path cannot be examined |
| `fs.info(path, follow=true)` | `Result[FileInfo, IoError]` |
| `fs.list_dir(path)` | `Result[list[string], IoError]`: names, sorted, without `.` and `..` |
| `fs.walk(path)` | `Result[list[string], IoError]`: every file and directory below, as paths, sorted |
| `fs.glob(pattern)` | `Result[list[string], IoError]`, sorted |
| `fs.make_dir(path, parents=false)` | `Result[None, IoError]` |
| `fs.rename(source, target)` | `Result[None, IoError]`; replaces an existing file |
| `fs.copy(source, target)` | `Result[None, IoError]`: content and permissions of one file |
| `fs.remove(path)` | `Result[None, IoError]`: a file or a link |
| `fs.remove_dir(path, recursive=false)` | `Result[None, IoError]` |
| `fs.make_link(target, path)` | `Result[None, IoError]`: a symbolic link at `path` |
| `fs.read_link(path)` | `Result[string, IoError]`: the target of a symbolic link |
| `fs.set_mode(path, mode: int32)` | `Result[None, IoError]`: POSIX permission bits |
| `fs.temp_dir()` | `Result[string, IoError]`: a new private directory, which the caller removes |
| `fs.temp_file()` | `Result[File, IoError]`: a file without a name that disappears when closed |
| `fs.current_dir()` | `Result[string, IoError]` |

```sigil
export record FileInfo:
    kind: string            # 'file', 'directory', 'link' or 'other'
    size: int64
    modified_ms: int64      # milliseconds since 1970-01-01 UTC
    mode: int32             # POSIX permission bits
```

- With `parents=true`, `make_dir` creates missing parents, and an existing
  directory is success. Without it, an existing path is `AlreadyExists`.
- `remove_dir` without `recursive` fails with `NotEmpty`. With it, links are
  removed and never followed, also when another process changes the tree
  meanwhile. An empty path, the root directory, and a path that ends in `.` or
  `..` are `InvalidArgument` then.
- `walk` does not enter directories through links. Its paths start with the path
  it was given.
- `glob` knows `*`, `?`, `[abc]`, `[a-z]`, `[!abc]`, and a whole part `**` for
  any number of directories, which does not enter links either. `**` at the end
  means everything below. A name that starts with `.` needs a part that starts
  with `.`. A pattern that ends in `/` finds directories. No match is an empty
  list.
- `walk` and `glob` fail on a directory that they may not read or a path that
  is too long, rather than give a part of the answer. One that goes away or
  stops being a directory meanwhile is skipped.
- `copy` empties the target only after it knows that it is another file, and
  before it gives it the permissions of the source; a copy onto itself is
  `InvalidArgument`. A target of another owner keeps its permissions. A target
  that is a directory is `IsDirectory`. A failure to read names the source.
- `temp_dir` and `temp_file` use the directory in the `TMPDIR` variable as it
  is, relative or not, or `/tmp`. A `TMPDIR` that is not UTF-8 is
  `InvalidData`.
- `rename` across file systems is `Other`, with the number of `EXDEV`; copy and remove instead.
- A name that is not UTF-8 cannot be a Sigil string that opens the file again.
  `list_dir`, `walk`, and `glob` return `InvalidData` for a directory with
  such a name rather than hide the file.

Checking first and acting later is a race. `fs.create_new` and the reasons
answer "does it exist?" in the same step as the action.

## `std.files.path`

Pure functions on text. They never touch the file system, except
`absolute`, which reads the current directory.

| Call | Result |
|---|---|
| `path.join('a', 'b')` | `'a/b'`; an absolute second part replaces the first |
| `path.join_all(['a', 'b', 'c'])` | `'a/b/c'` |
| `path.name('/a/b.tar.gz')` | `'b.tar.gz'` |
| `path.stem('/a/b.tar.gz')` | `'b.tar'` |
| `path.extension('/a/b.tar.gz')` | `'.gz'`, or `''` |
| `path.parent('/a/b')` | `'/a'`; `'.'` for a single name, so that it always names a directory |
| `path.parts('/a/b')` | `['/', 'a', 'b']` |
| `path.with_extension('a.txt', '.md')` | `'a.md'`; `'md'` gets its dot too |
| `path.normalize('a/./b/../c')` | `'a/c'` |
| `path.relative(path, base)` | `Option[string]`, `None` when only the file system could tell |
| `path.matches('a.txt', '*.txt')` | `bool`: one name against one part of a `glob` pattern |
| `path.is_absolute(path)` | `bool` |
| `path.absolute(path)` | `Result[string, IoError]` |

Paths are strings, not a separate type: they come from arguments and literals
and go to calls that take strings. `join` takes exactly two parts, because
Sigil functions have no variadic parameters; `join_all` takes a list.
`normalize` works on the text, so it can change the meaning of a path that goes
through a link. `absolute` therefore does not normalize.

A name is the stem and the extension together. The dots that start a hidden
name do not start an extension: `.profile` has none. A path without a name,
such as `/` or `..`, is returned as it is by `with_extension`.

## `std.files.io`: readers, writers, and buffers

```sigil
export protocol Reader:
    fn read(self, count: int32) -> Result[Option[list[byte]], IoError] & {Blocking}:
        ...
    fn read_line(self) -> Result[Option[string], IoError] & {Blocking}:
        ...
    fn read_text(self) -> Result[string, IoError] & {Blocking}:
        ...

export protocol Writer:
    fn write(self, text: string) -> Result[None, IoError] & {Blocking}:
        ...
    fn write_bytes(self, data: list[byte]) -> Result[None, IoError] & {Blocking}:
        ...
    fn flush(self) -> Result[None, IoError] & {Blocking}:
        ...
```

`File`, `Buffer`, and the standard streams satisfy them by their methods
([SEP-017](017-protocols.md)). A function that takes a `Writer` can write to a
file in the program and to a buffer in its test.

`io.buffer(text='')` returns a `Buffer`, a growing sequence of bytes in
memory. It has the reading and writing methods of `File`, and a `flush` that does
nothing. It has no position to set and nothing to close. Writes go to the end.
Reads start at the beginning and have their own position, so a program can
write and then read what it wrote.

| Extra method of `Buffer` | Result |
|---|---|
| `text()` | `Result[string, IoError]`, all the content; `InvalidData` if it is not UTF-8 |
| `bytes()` | `list[byte]`, a copy of all the content |
| `size()` | `int64` |
| `len()` | `int64`, the same as `size()`, so `len(buffer)` works (issue #171) |
| `clear()` | `None`, empties it |

The methods of `Buffer` do not block. They can be called in async code, but a
call through `Reader` or `Writer` cannot, because the protocol has the effect.

| Call | Value |
|---|---|
| `io.stdin()` | a `File` that reads; shares its buffer with `input()` |
| `io.stdout()` | a `File` that writes; shares its buffer with `print` |
| `io.stderr()` | a `File` that writes without buffering |

Closing one of them flushes it and leaves the descriptor open. Dropping it does
nothing: `io.stdout().write('x')` stays in the buffer that `print` uses, which
is written when it is full, when it is flushed, and when the program ends.
`io.stdin()` and `io.read_line()` have separate buffers, as SEP-040 says of
`input()`.

## Errors

A failure is an `IoError`, whose `reason` is an `IoReason`
([SEP-061](061-errors-of-the-standard-library.md)):

| Reason | Meaning |
|---|---|
| `IsDirectory` | a directory where a file is needed |
| `NotDirectory` | a file where a directory is needed |
| `NotEmpty` | the directory still has entries |
| `NoSpace` | the disk or the quota is full |
| `NotFound`, `AlreadyExists`, `PermissionDenied` | what the system says about the path |
| `InvalidData` | text or a name that is not UTF-8 |
| `InvalidArgument` | an empty path, or one with a NUL character |
| `Closed` | the file was closed before |
| `Other { errno }` | any other failure, with the number of the system |

The async functions use the same reasons. A file that is not regular, such as a
pipe or a device, is `InvalidArgument` for them. The synchronous functions
accept devices and pipes, since they may wait. Writing to a named pipe whose
reader has gone is `Other`. On standard output it ends the program, as it
does for `print` and for most programs in a shell pipeline.

`message` names the operation and the path:
`read_text 'notes.txt': No such file or directory`.
An empty path, or one with a NUL character, is `InvalidArgument`.

A synchronous `main` may return `Result[None, IoError]`. An error is printed
as `io error [NotFound]: message`, and the program exits with status 1, as with an
async `main`.

## Implementation notes

- `File` and `Buffer` are classes in `io.sl`, because `io.stdin()` returns a
  `File`; `std.files.fs` exports `File` too. Both wrap a private compiler-owned
  handle, the type that flushes and closes on its last release. The handle type
  and its natives are private entries of the SEP-042 table, so only the standard
  modules can make one.
- An open file is a C stream, so `print`, `input()`, and the files of the
  standard streams share their buffers. A pipe or a terminal opened with `edit`
  gets two, one for each direction.
- What Sigil code can express at a fair cost stays in Sigil: `walk`, `glob`,
  and all of `std.files.path`. `read_lines` is native, because it checks and splits
  the file in one pass. `copy` is native, because it compares the open files and
  empties the target before it sets the permissions.
- Descriptors are opened with `O_CLOEXEC`. Interrupted calls are retried, and
  short writes are continued.
- `remove_dir(recursive=true)` uses `openat` with `O_NOFOLLOW` and
  `unlinkat`. It keeps one descriptor open per level, so a tree deeper than the
  limit of the process fails with `Other`.
- Importing `std.files.io` links libuv today. `std.files.fs` imports `std.files.io` for
  `IoError`, so the rule becomes: libuv is linked when a module **uses** a
  native that waits, not when it imports `std.files.io`. The compiler drops the
  callable forms of unused natives and looks at what remains. This amends SEP-040 and
  SEP-042.
- A native that returns a `Result` directly writes it through a pointer, its
  last argument. A record that large has no portable return convention between
  LLVM and C.
- The fixed element size of `list[byte]` makes whole-file reads one
  allocation. A file larger than memory fails like any allocation; use `read`.

## Delivery

Each step is a pull request with its code, tests, and guide text.

1. Errors, `Result[None, IoError]` from a synchronous `main`, libuv linked
   by use, and the whole-file functions with `exists`, `is_file`, `is_dir`,
   `info`, `list_dir`, `make_dir`, `rename`, `remove` and `remove_dir`.
2. `File`, buffering, `Reader`, `Writer`, `Buffer`, and the standard streams.
3. `std.files.path`, `walk`, `glob`, `copy`, atomic writes, links, modes, and
   temporary files.
4. The functions for async code in `std.files.io` (SEP-040 phase 2).

Tests cover, natively and under AddressSanitizer: every reason, names with
spaces and non-ASCII characters, empty files, files larger than the buffer, a
last line without a newline, invalid UTF-8, mixed reads and writes, a full
device (`/dev/full`), closing twice, use after close, files dropped without
`close`, files in collections and closures, recursive removal beside links, and
the check errors in async code. A performance test reads and writes a 64 MiB
file and one million lines.

Linux runs in CI and macOS is best effort. Windows waits for SEP-040.

## Not included

File locks, memory mapping, watching for changes, compressed files, other text
encodings, ownership and access lists, and an async `File`. Each can be added
later without changing this API.

## Alternatives considered

- **Mode strings, as in Python's `open(path, 'rb+')`:** one function, but the
  string is checked only at run time and sets several things at once.
- **A `with` block:** needs new syntax for something reference counting
  already does. SEP-024 may add `defer` for other uses.
- **Only async functions:** one set of names, but every script would need an
  async `main`.
- **Functions that work in both kinds of code:** hides whether a call stops
  the event loop.
- **A `Path` type:** safer joins, but a conversion at every boundary.
- **Replacing invalid UTF-8 when reading:** never fails, but loses data
  without a warning.
- **`for line in file` with `IoError`:** reads best, but iterator failures are
  `PipelineError` everywhere else.

## See also

- [Result and Try](018-result-and-try.md)
- [Algebraic Effects](022-effects.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Standard Library Modules](042-standard-library-modules.md)
- [Child Processes and Shared Buffers](044-process.md)

## Revision history

### Update — 2026-12-28

- Linked file I/O to its error and executor contracts and to iterator and binary
  consumers.
