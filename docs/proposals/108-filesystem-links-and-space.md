---
sep: 108
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [filesystem, system]
depends-on: [056, 061]
related: [044]
---

# Filesystem Links, Permissions and Space

> **Status:** accepted on 2026-12-29. Implementation tracked in [#736](https://git.rdenadai.dev/rdenadai/sigil/issues/736).

## Motivation

[SEP-056](056-files-and-io-buffers.md) already provides
`fs.read_link(path: string) -> Result[string, IoError]`. It returns the stored
target of the final symbolic link, preserving relative components even when
the target is missing. Tools still need to create links, manage permissions
and check available disk space.

## Interfaces

Extend `std.files.fs` with synchronous blocking operations using
`IoError` from `std.files.io`. Each path is a string. Existing `info`
and its `follow` switch keep their meaning.

- `fs.symlink(target: string, path: string) -> Result[None, IoError]`
  creates a symbolic link at path. The target may be absent.
- `fs.hard_link(target: string, path: string) -> Result[None, IoError]`
  creates a second directory entry for an existing regular file. Reject
  a directory or symbolic link as the final source component.
- `fs.disk_usage(path: string) -> Result[DiskUsage, IoError]` follows links
  and reports `total`, `free` and `available` in bytes as int64 fields.
- `fs.permissions(path: string) -> Result[Permissions, IoError]` reads the
  nine ordinary permission bits. `Permissions` is a record with `owner`,
  `group` and `others` fields of type `Access`. Each Access has boolean
  fields `read`, `write` and `execute`.
- `fs.set_permissions(path: string, permissions: Permissions) -> Result[None, IoError]`
  replaces those nine bits on one existing regular file or directory.
  Both permission operations reject a final symbolic link. They never
  recurse or change ownership.

## Complete example

Run in an empty scratch directory on a filesystem supporting both kinds
of link. A second invocation encounters an existing destination.

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn main() -> Result[None, IoError]:
    try fs.write_text('draft.txt', 'hello')
    let owner = fs.Access { read: true, write: true, execute: false }
    let no_access = fs.Access { read: false, write: false, execute: false }
    let private_mode = fs.Permissions { owner: owner, group: no_access, others: no_access }
    try fs.set_permissions('draft.txt', private_mode)
    try fs.hard_link('draft.txt', 'copy.txt')
    try fs.symlink('draft.txt', 'latest')
    print(try fs.read_link('latest'))        # draft.txt
    let mode = try fs.permissions('copy.txt')
    print(mode.group.read)                   # false
    let space = try fs.disk_usage('.')
    print(space.available)
    return Ok(None)
```

A hard link shares data and permissions with the original. A symbolic
link stores a path resolved relative to its containing directory. Changing
permissions after writing leaves a window with the file's creation mode.
Use a private directory for sensitive data.

## Semantics and errors

Creation never replaces a destination, including a dangling link. Never
create missing parents. Reject embedded NUL before crossing the platform
boundary. Reading a dangling link succeeds. Reading a non-link gives
`InvalidArgument`, a missing entry gives `NotFound`, and a target that
cannot round-trip through UTF-8 gives `InvalidData`.

Keep [SEP-061](061-errors-of-the-standard-library.md) reasons for
`AlreadyExists`, `PermissionDenied`, `NotDirectory` and other existing
cases. Use `Other { errno }` with the operation and a clear explanation
for unsupported operations, cross-device hard links or overflow where
no specific reason exists. No new variant is required.

Permissions describe mode bits. They cannot establish effective access
under ACLs, mount policies or process credentials. Preserve `FileInfo.mode`
for raw inspection. Reject writes to objects with special mode bits
rather than accidentally clearing or restoring those bits. On systems
without a faithful representation, return an unsupported-operation error.
Never report success for a partial translation.

Disk usage distinguishes all free bytes from bytes ordinarily available
to the caller. Multiply allocation units by counts using checked
arithmetic. A result is a point-in-time observation, never a reservation.

## Implementation notes and performance

Keep validation, conversion and records in Sigil. Reuse the file runtime
for platform calls and native error conversion. Reuse the existing link reader
for round-trip tests. Protect permission writes
against a final link substitution using a stable object handle and
a supported no-follow operation. If a backend cannot enforce the
required identity and link rules, fail before modifying anything.
Intermediate directories may follow links. These calls provide no
sandbox for untrusted paths.

Measure calls per second and peak memory for short and long targets,
failed operations and repeated permission and space queries in
`tests/benchmarks/`. Separate warm filesystem caches from cold runs.
Target O(target length) storage for link reads and constant scratch
beyond path encoding for other operations. No directory walks.

## Decisions and alternatives considered

Named access flags avoid mixing a raw file type, special bits and ordinary
permissions. Copying on a cross-device failure would lose shared identity.
Keep asynchronous wrappers on the existing async I/O path as separate
work. Ownership changes and ACL editing are outside this interface.

## Validation

Use isolated temporary trees. Check relative and dangling links, shared
hard-link mode changes, existing destinations, non-UTF-8 targets, missing
parents, final link substitution, special modes and unsupported platforms.
Use synthetic filesystem counts for overflow and reserved blocks. Exercise
cross-mount errors where available. Verify that failed operations leave
both source and destination unchanged.

## Revision history

### Update — 2026-12-28

- Added hard links and typed permission changes. Specified final-link handling and the
  limitations of portable permission bits.
- Indexed the proposal under `filesystem`, `system` and recorded prerequisites for
  implementation planning.
- Moved `fs.read_link` to the existing SEP-056 behavior. Relative and
  dangling link reads already work and remain regression cases.

### Update — 2026-12-29

- Accepted the filesystem extensions. Existing link reads remain supported.
