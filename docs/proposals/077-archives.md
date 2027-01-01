---
sep: 077
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [filesystem, serialization]
depends-on: [056, 076]
related: []
---

# ZIP and TAR Archives

> **Status:** implemented. Answers #344. Uses `std.files.gzip` (#343) for `.tar.gz`.

**Guide:** [`std.files.archive`](../lang/std/files/archive.md). **Example:** [`33-archives.sl`](../examples/02-intermediate/33-archives.sl).

## Motivation

Downloads, backups, and reports are files that hold other files. Unpacking one is also a known way
to attack a program: an entry named `../../.ssh/authorized_keys` writes outside of the folder.

## Proposal

One module for both formats:

```sigil
import std.files.archive as archive

fn main() -> Result[None, Error]:
    let out = try archive.create('report.zip')
    try out.add('data/sales.csv')                         # a file or a folder of the disk
    try out.add_text('README.txt', 'Sales of December')
    try out.close()

    let report = try archive.open('report.zip')
    for entry in report.entries():
        print(`{entry.path} {entry.size}`)
    print(try report.read_text('README.txt'))
    try report.extract_to('unpacked')
    return Ok(None)
```

`open` looks at the content to know the format. `create` looks at the name: `.zip`, `.tar`,
`.tar.gz`, or `.tgz`.

| Function | Options |
|---|---|
| `open(path, password='')` | |
| `create(path, password='', level=6)` | `level` from 0, only stored, to 9, the smallest |

### Reading

| Method | Result |
|---|---|
| `entries()` | `list[Entry]`: `path`, `size`, `modified` as a `Timestamp`, and `kind`: `File`, `Folder`, `Link`, or `Other` |
| `read_text(path)`, `read_bytes(path)` | the content of one entry, at most 100 MB, or `limit=` |
| `open_file(path)` | a `File`, for an entry that does not fit in memory |
| `extract_to(folder, limit=10_000_000_000, max_entries=100_000, overwrite=false)` | writes all entries |

### Writing

| Method | Meaning |
|---|---|
| `add(path, name='')` | a file or a folder with all that is in it; `name` is its place in the archive |
| `add_text(name, text)`, `add_bytes(name, data)` | an entry from memory |
| `close()` | finishes the archive. Without it, the file is not complete |

### Passwords

| | ZIP | TAR |
|---|---|---|
| has passwords | yes | no: `password` is an error |

- `create` with a password uses AES-256, which 7-Zip, WinZip, and most tools open.
- `open` also reads the old method of ZIP, because many files have it. `create` does not write it:
  it can be broken in minutes.
- **The names of the entries stay readable** in a ZIP, only the content is hidden.
- A wrong password is an error of its own, before any file is written. The formats have only a check
  of one byte (old) or two bytes (AES) for this; a wrong password that passes it is `Damaged`.

### Safe by default

`extract_to` stops with an error, and there is no option to allow it, when an entry

- has an absolute path, or leaves the folder with `..`,
- is a link that points out of the folder, or goes through one,
- is a device or another special file,
- has the same path as another entry. Only a folder can be there twice.

All paths are checked before the first file is written. The limits count what is really written,
not what the archive says. When something fails later, what was written stays, and the error names
the entry. Permissions are kept, without `setuid`; owners are not. A link that is on the disk
already, in the way of an entry, is an error too.

### `ArchiveError`

It has a `message` and a `reason`: `NotAnArchive`, `Damaged`, `Unsafe`, `TooLarge`,
`WrongPassword`, `NotFound`, `AlreadyExists`, or `Other` for the disk. The reason is an enum,
`ArchiveReason`, and so is `EntryKind`.

## Implementation notes

- In Sigil, on top of `std.files.fs` and `std.files.gzip`. AES and HMAC come from the OpenSSL of the
  system, loaded when a program first uses a password and not linked
  ([SEP-094](094-native-dependencies.md#archive-passwords)).
- ZIP64 for large files, and the long names of TAR (ustar, pax, GNU).
- Reads and writes the disk, so it blocks, as `std.files.fs` does. An async program does it in a worker.
- Tests: `zip`, `unzip`, `tar`, `7z`, and Python as the other side; each attack from above; bombs;
  an archive that is cut at each place; names that are not UTF-8.

## Alternatives considered

- **`std.zip` and `std.tar`.** The same functions twice, and the program would have to look at the
  name.
- **An option for unsafe archives.** Who needs one can read the entries, and write them where they
  belong.

## Decisions

| Question | Decision |
|---|---|
| Passwords now, or later? | now, with AES |
| An existing file: error, or replace it? | an error; `overwrite=true` replaces it |
| A hard link of a TAR | a `File` with the content of the other one; to a name that is not there, `Other` |
| The time of a ZIP without a zone | counts as UTC, so that the answer is the same everywhere |
| Names that are not UTF-8 | in a ZIP the alphabet of DOS (CP437); in a TAR, U+FFFD for the wrong bytes |
| `name` of `add` when it is empty | the path, without `/` or `..` at its start |
| An error in the middle of an entry | the writer refuses all later calls, also `close` |
| A TAR without its last block of zeros | `Damaged`, because it can be cut |
| How many entries `open` reads | at most 1,000,000, which `TooLarge` tells |

## Not included

- Changing an archive in place, archives from the network without a file, and `.7z`, `.rar`,
  `.zst`.

## Revision history

### Update — 2026-12-28

- Recorded file I/O and gzip as prerequisites for archive operations.

### Update — 2026-12-30

- Corrected how OpenSSL is used: it is loaded while the program runs, not linked.
