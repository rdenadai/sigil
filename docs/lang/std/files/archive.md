# `std.files.archive`: ZIP and TAR Files

**Status: implemented.**

`std.files.archive` packs files and folders into one file, and unpacks them: `.zip`, `.tar`, `.tar.gz`,
and `.tgz`.

```sigil
import std.files.archive as archive

fn main() -> Result[None, Error]:
    let out = try archive.create('report.zip')
    try out.add('data')                    # a file, or a folder with all that is in it
    try out.add_text('README.txt', 'Sales of December')
    try out.close()

    let report = try archive.open('report.zip')
    for entry in report.entries():
        print(`{entry.path} {entry.size}`)
    print(try report.read_text('README.txt'))
    try report.extract_to('unpacked')
    return Ok(None)
```

Run [`33-archives.sl`](../../../examples/02-intermediate/33-archives.sl) for a complete program.

A program with this module needs the zlib library of the system, and OpenSSL when it uses a
password; see [Install](../../getting-started.md#install). Other programs do not.

## Reading

```text
fn open(path: string, password: string = '') -> Result[Archive, ArchiveError]
```

`open` looks at the content of the file to know the format, not at its name. An `Archive` has:

```text
fn entries() -> list[Entry]
fn read_bytes(path: string, limit: int64 = 100000000) -> Result[list[byte], ArchiveError]
fn read_text(path: string, limit: int64 = 100000000) -> Result[string, ArchiveError]
fn open_file(path: string) -> Result[File, ArchiveError]
fn extract_to(folder: string, limit: int64 = 10000000000, max_entries: int64 = 100000, overwrite: bool = false) -> Result[None, ArchiveError]
```

- An `Entry` has a `path`, a `size` in bytes, the time `modified` as a
  [`Timestamp`](../chrono/time.md), and a `kind`, which is an `EntryKind`: `File`, `Folder`, `Link`, or `Other`.
- `read_bytes` and `read_text` take one entry into memory. More than `limit` bytes are an error.
- `open_file` is for an entry that does not fit in memory: it gives a [`File`](io.md), with `lines`
  and `read`.
- `extract_to` writes all entries into a folder, and makes the folder if it is not there. A file
  that exists already is an error, unless `overwrite` is `true`.

A `.tar.gz` has no list of its entries, so `open` goes through all of it once. Many single reads
from a large one are slow too: `extract_to` goes through it one more time.

## Writing

```text
fn create(path: string, password: string = '', level: int32 = 6) -> Result[ArchiveWriter, ArchiveError]
```

`create` looks at the name to know the format. `level` goes from 0, which only stores, to 9, the
smallest; a `.tar` is never compressed. An `ArchiveWriter` has:

```text
fn add(path: string, name: string = '') -> Result[None, ArchiveError]
fn add_text(name: string, text: string) -> Result[None, ArchiveError]
fn add_bytes(name: string, data: list[byte]) -> Result[None, ArchiveError]
fn close() -> Result[None, ArchiveError]
```

- `name` is the place in the archive. Without it, `add` takes the path, without a `/` or a `..` at
  its start. `name='.'` puts what is in a folder at the top of the archive.
- Links in a folder stay links. A path that you give yourself is followed.
- **An archive is complete only after `close`.** After an error in the middle of an entry, the
  archive cannot be finished, and `close` gives that error too.

## Passwords

```sigil
let out = try archive.create('private.zip', password=secret)
let again = try archive.open('private.zip', password=secret)
```

- Only a ZIP can have one. For a TAR it is an error.
- `create` uses AES-256, which 7-Zip, WinZip, and most tools open. The program `unzip` does not.
- `open` also reads the old method of ZIP, which is easy to break. `create` never writes it.
- **The names, the sizes, and the times stay readable.** Only the contents are hidden.
- A wrong password is the reason `WrongPassword`, and `extract_to` finds it before it writes
  anything. The format has only a short check for that: one wrong password in 256 passes the old
  one, and one in 65,536 the check of AES. Then the reason is `Damaged`, and no wrong byte counts as
  right.

## An archive can be an attack

An entry with the name `../../.ssh/authorized_keys` would write outside of the folder, and a file of
some kilobytes can become gigabytes. So `extract_to` stops, and no option allows it, when an entry

- has an absolute path, or leaves the folder with `..`,
- is a link that goes out of the folder, or has a link or a file in its path,
- is a device or another special file,
- has the path of another entry.

It checks all of this, the size, and the number of the entries before it writes the first file. It
also refuses a link that is in the folder already and in the way. If the disk is full or the data
is damaged later, what is written until then stays.

Files keep their permissions, but not the ones that give the rights of the owner (`setuid`), and
not their owners.

## Errors

An `ArchiveError` has a `message` and a `reason`:

| `ArchiveReason` | Meaning |
|---|---|
| `NotAnArchive` | the file is no ZIP or TAR, or the name for `create` has another ending |
| `Damaged` | a part is missing or wrong, or a checksum is |
| `Unsafe` | an entry that `extract_to` refuses, or a name with `..` for `add` |
| `TooLarge` | more bytes or entries than the limit |
| `WrongPassword` | the password is missing or wrong, or the archive is a TAR |
| `NotFound` | the archive has no such entry, or the disk no such file |
| `AlreadyExists` | the file is there, or the archive has the name already |
| `Other` | the disk, or a compression that is not supported |

These functions read and write files, so [async code](../../04-expert/02-async.md) runs them in a
[worker](../concurrent/worker.md).

[Standard library](../README.md)

Designed in: [SEP-077: ZIP and TAR Archives](../../../proposals/077-archives.md).
