# Files

**Status: partial.** Whole-file calls and directories work. Open files,
buffers, and `std.path` are planned. See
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

Run [`22-files.sl`](../../examples/02-intermediate/22-files.sl) for a complete
program.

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
| `io_failure` | any other failure |

When `main` returns the error, the program prints
`io error [code]: message` and exits with status 1.

Do not test with `fs.exists` first to avoid an error: another program can
change the file in between. Make the call and check the code.

## Async code

These calls stop the whole thread, so `async fn` cannot use them. The compiler
reports the call. Async functions for files are planned.
