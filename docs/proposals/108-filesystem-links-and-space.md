---
sep: 108
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Filesystem Links and Space

> **Status:** proposed. Answers [#736](https://git.rdenadai.dev/rdenadai/sigil/issues/736).

## Motivation

[SEP-056](056-files-and-io-buffers.md) and `std.files.fs` already describe file
copy, rename, removal and metadata. A tool that needs the literal target of
a symbolic link or the available space at a directory lacks a stdlib query.

## Proposed interfaces

| Candidate interface | Behavior |
| --- | --- |
| `fs.read_link(path: string) -> Result[string, IoError]` | Read the final symbolic link's stored target verbatim as a string. |
| `fs.symlink(target: string, path: string) -> Result[None, IoError]` | Create one symbolic link. Its target may be absent. |
| `fs.disk_usage(path: string) -> Result[DiskUsage, IoError]` | Return byte counts `total`, `free`, and `available` for the filesystem containing the path after resolving links. |

```sigil
import std.files.fs as fs

fn main():
    print(fs.disk_usage('.'))
```

## Semantics

`read_link` leaves a relative target relative and still succeeds for a dangling
link. A non-link and a missing final path receive distinct actionable errors.
Report a target that cannot be represented as UTF-8 instead of substituting
characters that would identify a different path. `symlink` never replaces an
existing entry, including a dangling link. Do not create parent directories
implicitly. Missing parents and unsupported filesystems use the existing typed
error conventions of [SEP-061](061-errors-of-the-standard-library.md).

`free` is all unused space reported by the filesystem, while `available` is
what the caller can ordinarily allocate. Use the filesystem allocation units
to convert to bytes, with overflow detected instead of wrapping. These values
are observations, not reservations. The calls use the synchronous file I/O
contract of the module. Async counterparts need the established async I/O
route and can follow after the synchronous contract is settled.

`FileInfo.mode` already exposes mode bits. Start any permission proposal
with a portable read-only interpretation of the existing metadata where it is
available. Defer permission mutation and hard links until platform-specific
error and ownership requirements justify separate interfaces. Existing child
process `cwd` and `env` parameters remain the way to change a child's context.

## Validation

Test dangling and relative links, existing paths, invalid encodings, missing
parents, unsupported operations and path resolution across mounts. Use
synthetic filesystem readings for overflow, and verify portable relationships
among byte counts without asserting that available space stays constant.
