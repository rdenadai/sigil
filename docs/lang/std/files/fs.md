# `std.files.fs`: Files and Directories

**Status: implemented.** Linux is tested, macOS is best effort, and Windows is
not supported yet.

`std.files.fs` reads, writes, lists, copies, and removes files. Learn it in
[Files](../../02-intermediate/08-files.md).

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn main() -> Result[None, IoError]:
    let folder = try fs.temp_dir()
    let path = `{folder}/notes.txt`
    try fs.write_text(path, 'milk\nbread\n')
    try fs.append_text(path, 'eggs\n')
    print(try fs.read_lines(path))
    print((try fs.info(path)).size)
    try fs.remove_dir(folder, recursive=true)
    print(fs.exists(path))
    return Ok(None)
```

This prints `[milk, bread, eggs]`, `16`, and `false`. The programs
[`22-files.sl`](../../../examples/02-intermediate/22-files.sl),
[`22b-open-files.sl`](../../../examples/02-intermediate/22b-open-files.sl), and
[`22c-paths-and-names.sl`](../../../examples/02-intermediate/22c-paths-and-names.sl)
show more.

Every call except `current_dir` stops the thread, so `async` code cannot use it.
Await [the functions of `std.files.io`](io.md#async-functions) with the same names there.

## Whole files

```text
fn read_text(path: string) -> Result[string, IoError]
fn read_bytes(path: string) -> Result[list[byte], IoError]
fn read_lines(path: string) -> Result[list[string], IoError]
fn write_text(path: string, text: string, atomic: bool = false) -> Result[None, IoError]
fn write_bytes(path: string, data: list[byte], atomic: bool = false) -> Result[None, IoError]
fn append_text(path: string, text: string) -> Result[None, IoError]
```

- `read_lines` leaves out the line endings.
- `write_text` and `write_bytes` replace the content, and `append_text` adds at
  the end. All three create a missing file, but not a missing directory.
- With `atomic=true`, the new content takes the name of the file in one step, so
  no other program sees half of it.
- Text is UTF-8. Reading other text is an `InvalidData` error.

## Open files

```text
fn open(path: string) -> Result[File, IoError]
fn create(path: string) -> Result[File, IoError]
fn create_new(path: string) -> Result[File, IoError]
fn append(path: string) -> Result[File, IoError]
fn edit(path: string) -> Result[File, IoError]
fn temp_file() -> Result[File, IoError]
```

| Call | Use |
|---|---|
| `open` | read an existing file |
| `create` | write a new file, or empty an existing one |
| `create_new` | write a new file; `AlreadyExists` if there is one |
| `append` | write at the end |
| `edit` | read and write an existing file |
| `temp_file` | read and write a file that disappears when closed |

`std.files.fs` exports the type `File` too. Its methods are in
[`std.files.io`](io.md#file).

## Information

```text
fn exists(path: string) -> bool
fn is_file(path: string) -> bool
fn is_dir(path: string) -> bool
fn info(path: string, follow: bool = true) -> Result[FileInfo, IoError]
```

`FileInfo` is a record:

| Field | Value |
|---|---|
| `kind: string` | `'file'`, `'directory'`, `'link'`, or `'other'` |
| `size: int64` | the size in bytes |
| `modified_ms: int64` | the time of the last change, in milliseconds since 1970 |
| `mode: int32` | the permission bits |

`info` describes the target of a link, unless you pass `follow=false`.

`exists`, `is_file`, and `is_dir` give `false` when the path is not there, and also when
your program cannot see it. The error of `info` has the reason.

## Directories and names

```text
fn list_dir(path: string) -> Result[list[string], IoError]
fn walk(path: string) -> Result[list[string], IoError]
fn glob(pattern: string) -> Result[list[string], IoError]
fn make_dir(path: string, parents: bool = false) -> Result[None, IoError]
fn remove_dir(path: string, recursive: bool = false) -> Result[None, IoError]
fn copy(source: string, target: string) -> Result[None, IoError]
fn rename(source: string, target: string) -> Result[None, IoError]
fn remove(path: string) -> Result[None, IoError]
fn make_link(target: string, path: string) -> Result[None, IoError]
fn read_link(path: string) -> Result[string, IoError]
fn set_mode(path: string, mode: int32) -> Result[None, IoError]
fn current_dir() -> Result[string, IoError]
fn temp_dir() -> Result[string, IoError]
```

- `list_dir` gives names, and `walk` the paths of everything below. Both sort
  their result, and so does `glob`.
- `make_dir(path, parents=true)` creates the missing parents and accepts a
  directory that exists.
- `remove` takes a file or a link. `remove_dir` takes an empty directory;
  `recursive=true` deletes everything below it too. It removes links without
  following them, and refuses the root directory and paths that end in `.` or
  `..`.
- `copy` copies the content and permissions of one file. A target of another
  owner keeps its permissions.
- `rename` replaces an existing file.
- `make_link` makes a symbolic link at `path`.
- `set_mode` takes permission bits such as `0o644`.
- `temp_dir` makes a private directory, which you remove.

### Patterns of `glob`

| Pattern | Matches |
|---|---|
| `*` | any text in a name, also none |
| `?` | one character |
| `[abc]`, `[a-z]`, `[!abc]` | one of the characters, or none of them |
| `**` as a whole part | any number of directories |

`src/**/*.sl` finds the `.sl` files of `src` and below. Names that start with
`.` match only a part that starts with `.` too. A pattern that ends in `/`
finds directories. Put a special character in brackets to match it: `[*]`.
Neither `**` nor `walk` enters directories through links.

## Errors

The `reason` of an [`IoError`](io.md#ioerror) is an `IoReason`:

| Reason | Meaning |
|---|---|
| `NotFound` | no such file or directory |
| `AlreadyExists` | the name is taken |
| `PermissionDenied` | the system refused |
| `IsDirectory`, `NotDirectory` | the wrong kind of path |
| `NotEmpty` | the directory has entries |
| `NoSpace` | the disk or the quota is full |
| `InvalidData` | text or a name that is not UTF-8 |
| `InvalidArgument` | an empty path, or one with a NUL character |
| `Closed` | the file was closed before |
| `Other { errno: int32 }` | any other failure, with the number that the system gives it |

[Errors of files](../../02-intermediate/08-files.md#errors) shows how to use them.

[Standard library](../README.md)

Designed in: [SEP-056: Files, Paths, and I/O Buffers](../../../proposals/056-files-and-io-buffers.md).
