---
sep: 061
status: implemented
proposed: 2026-12-24
approved: 2026-12-24
implemented: 2026-12-24
superseded-by:
categories: [errors]
depends-on: [018, 049]
related: [056, 063]
---

# Errors of the Standard Library

> **Status:** implemented.

**Guide:** [Errors of files](../lang/02-intermediate/08-files.md#errors), [Standard library](../lang/std/README.md#errors). **Example:** [`22-files.sl`](../examples/02-intermediate/22-files.sl), [`16l-errors-of-several-types.sl`](../examples/03-advanced/16l-errors-of-several-types.sl), [`21c-async-files.sl`](../examples/04-expert/21c-async-files.sl).

Every error of `std` is a record with a `reason`, which is an enum, and a `message`. The
compiler checks the reasons that a program names, and a `match` can cover them all.

```sigil
import std.files.fs as fs
from std.files.io import IoError, IoReason

fn settings(path: string) -> Result[string, IoError]:
    let found = fs.read_text(path)
    return match found:
        Err(IoError { reason: IoReason.NotFound }) => Ok('color = blue')
        _ => found

fn advice(error: IoError) -> string:
    return match error.reason:
        NotFound => 'check the name'
        PermissionDenied => 'ask for access'
        Other { errno } => `the system says {errno}`
        _ => error.message
```

## Motivation

The errors had a `code: string`. `error.code == 'not_fuond'` compiled, and its branch never
ran. Nothing told a program that it forgot a case.

## The errors

```sigil
export enum IoReason:
    NotFound
    PermissionDenied
    AlreadyExists
    IsDirectory
    NotDirectory
    NotEmpty
    NoSpace
    InvalidData
    InvalidArgument
    Closed
    Other { errno: int32 }

export record IoError:
    reason: IoReason
    message: string
```

| Error | Enum | Reasons |
|---|---|---|
| `IoError` | `IoReason` | above |
| `NetError` | `NetReason` | `InvalidArgument`, `DnsFailed`, `ConnectionRefused`, `ConnectionReset`, `NetworkUnreachable`, `TimedOut`, `Closed`, `Backpressure`, `AddressInUse`, `PermissionDenied`, `Other` |
| `ProcessError` | `ProcessReason` | `InvalidArgument`, `NotFound`, `PermissionDenied`, `Closed`, `Backpressure`, `Other` |
| `SharedError` | `SharedReason` | `InvalidArgument`, `NotFound`, `AlreadyExists`, `PermissionDenied`, `Other` |
| `WorkerError` | `WorkerReason` | `Trapped`, `Cancelled`, `Failed`, `Closed`, `InvalidArgument`, `Other` |
| `MatrixError` | `MatrixReason` | `Ragged`, `Conversion`, `Overflow`, `Rank`, `Length`, `Shape`, `Size`, `Memory` |
| `RandomError` | `RandomReason` | `InvalidArgument`, `Unavailable` |

- **Each module has its own enum.** With one enum for all, a `match` would have to name
  reasons that cannot happen: `fs.read_text` has no `DnsFailed`.
- **`Other { errno: int32 }`** is a failure of the system without a name here. The number is
  0 when the system gives none. `message` has its text.
- **`message` is for a person.** It names the operation and the path. A program decides by
  the `reason`, never by the text.
- **`RefinementError`** has one reason only, so it keeps `type_name` and `message`.
- **`JsonError`** ([SEP-063](063-json.md)) and **`TomlError`** ([SEP-065](065-toml.md)) have a line, a column, and the path of a field, and no
  reason: a program does the same for every wrong text.

### The rule for a new error in `std`

A record with `message: string`, so that it conforms to `Error`
([SEP-058](058-core-protocols.md)). It has a `reason` when a program would act differently
for two failures, and other fields for what a program reads, such as a line and a column.

## Several modules in one function

`try` converts each error to `Error`, and a `match` finds the type again:

```sigil
fn describe(error: Error) -> string:
    return match error:
        IoError { reason: IoReason.NotFound } => 'no such file'
        NetError { reason: NetReason.TimedOut } => 'the server does not answer'
        _ => error.message
```

## New reasons

A later version can add a reason. A `match` that names every reason then has the error
`E0320` until the program handles the new one; a `match` with a final `_` goes on as it is.
The guide recommends the `_`.

## `main`

An `IoError` that `main` returns prints the name of its reason, and the exit status is 1:

```
io error [NotFound]: read_text 'a.txt': No such file or directory
```

## Files, with and without `await`

The functions have the same names in both modules. Those of `std.files.fs` stop the thread, and
those of `std.files.io` are awaited.

| `std.files.fs` | `std.files.io` |
|---|---|
| `read_bytes(path)` | `read_bytes(path)` |
| `write_bytes(path, data, atomic=false)` | `write_bytes(path, data, atomic=false)` |
| `read_text(path)` | `read_text(path)` |
| `write_text(path, text, atomic=false)` | `write_text(path, text, atomic=false)` |

`read_text` gives `InvalidData` for bytes that are not UTF-8.

## `fs.exists`

`exists`, `is_file` and `is_dir` give a `bool`. `false` means "not there, or not visible to
this program". When the difference matters, `fs.info(path)` gives the reason. A program that
wants to use the file opens it and looks at the reason: a check before that is out of date
when the file opens.

## Changes to existing programs

There is no period with both forms, because two fields that say the same would have to agree
for ever. The compiler shows each place, and its help names the new form.

| Before | Now |
|---|---|
| `error.code == 'not_found'` | `error.reason == IoReason.NotFound` |
| `error.code == 'io_failure'`, and `net_failure`, `process_failure`, `shared_failure`, `worker_failure` | `Other { errno }` |
| `io.read_file(path)` | `io.read_bytes(path)` |
| `io.write_file(path, data)` | `io.write_bytes(path, data)` |

A pipeline over `file.lines()` still fails with a `PipelineError`, whose `code` is a string
(see [Not included](#not-included)).

## Implementation

- The C runtime has an enum per module in the order of the variants, and one function that
  makes the value (`new_error` in `src/runtime/std/results.h`). A test compares the names in
  `src/std/*/*.sl` with those in C.
- A reason without fields is a constant. Only `Other` allocates.

## Alternatives considered

- **The error itself as an enum.** It has no `message`, so it is not an `Error`, and a program
  that only shows the problem would have to know every variant.
- **One error type for all modules.** `Error` already does that.
- **A mark for an enum that can grow.** It would turn off the check of coverage for everybody.
- **Checking the strings in the compiler.** It works only for literals, and gives no coverage.

## Not included

`PipelineError` ([SEP-018](018-result-and-try.md)) belongs to the language, not to `std`. Other
strings with a fixed set, such as `FileInfo.kind` and the modes of `process.start`, can
become enums in a change of their own.

## See also

- [SEP-040: Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [SEP-042: Standard Library Modules](042-standard-library-modules.md)
- [SEP-049: Sum Types](049-sum-types.md)
- [SEP-056: Files, Paths, and I/O Buffers](056-files-and-io-buffers.md)
- [SEP-058: Core Protocols](058-core-protocols.md)

## Revision history

### Update — 2026-12-28

- Linked standard library error records to Result propagation and sum types.
