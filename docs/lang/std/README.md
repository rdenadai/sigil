# Standard Library

These modules come with the compiler. Each page lists the names of its module,
with their signatures, their errors, and a small program.

| Module | Use it to | Learn it in |
|---|---|---|
| [`std.numbers.math`](math.md) | compute roots, powers, logarithms, and angles | |
| [`std.data.collections`](collections.md) | change a vector, map, or set and keep every old version; queues, maps in order, several values for one key, a cache | |
| [`std.numbers.matrix`](matrix.md) | create, join, compare, and convert matrices | [Matrices](../02-intermediate/11-matrices.md) |
| [`std.files.fs`](fs.md) | read, write, list, copy, and remove files | [Files](../02-intermediate/08-files.md) |
| [`std.files.path`](path.md) | join and split paths as text | [Files](../02-intermediate/08-files.md#paths) |
| [`std.files.io`](io.md) | use open files, buffers, and standard streams, and wait in async code | [Files](../02-intermediate/08-files.md#open-files), [Async](../04-expert/02-async.md#waiting-with-stdfilesio) |
| [`std.system.env`](env.md) | read program arguments and environment variables | |
| [`std.system.log`](log.md) | write what happens, with a time, a level, and fields | |
| [`std.system.settings`](settings.md) | fill a record from environment variables and a `.env` file | |
| [`std.formats.json`](json.md) | read and write JSON as maps, lists, and records | |
| [`std.formats.csv`](csv.md) | read and write CSV, also files larger than the memory | |
| [`std.formats.url`](url.md) | read, change, and write URLs | |
| [`std.network.http`](http.md) | send requests to a server, and answer them | |
| [`std.network.http_sync`](http.md) | the same without async | |
| [`std.data.sqlite`](sqlite.md) | keep data in tables, in a single file | |
| [`std.formats.toml`](toml.md) | read and write TOML, the format of configuration files | |
| [`std.chrono.time`](time.md) | measure time, read the clock, wait, and limit a wait | |
| [`std.concurrent.tasks`](tasks.md) | end work together with all the Tasks that it started | [Async](../04-expert/02-async.md#groups-of-tasks) |
| [`std.chrono.date`](date.md) | compute with days and months, and read and write dates in any time zone | |
| [`std.numbers.random`](random.md) | make random numbers, and secure bytes for secrets | |
| [`std.numbers.stats`](stats.md) | summarize numbers, compare two rows of them, and measure distances | |
| [`std.numbers.series`](series.md) | find values between measurements, areas below them, and smoother lines | |
| [`std.numbers.linalg`](linalg.md) | solve equations, fit lines, and find the rank and the inverse of a matrix | |
| [`std.numbers.cluster`](cluster.md) | find the rows most like one, and put rows into groups | |
| [`std.numbers.fuzzy`](fuzzy.md) | decide by rules without exact limits, such as "if it is warm" | |
| [`std.formats.regex`](regex.md) | check, search, replace, and split a text by a pattern | |
| [`std.formats.encoding`](encoding.md) | write bytes as hex or base64, and text as bytes, and read them back | |
| [`std.formats.binary`](binary.md) | read and write numbers and text in bytes, as file formats and protocols do | |
| [`std.files.digest`](digest.md) | check data, sign messages, and store passwords | |
| [`std.files.gzip`](gzip.md) | read and write compressed data and `.gz` files | |
| [`std.formats.uuid`](uuid.md) | name rows and requests, and read such names | |
| [`std.language.weak`](weak.md) | refer to an object without keeping it alive | [Classes](../02-intermediate/04-classes.md#objects-that-refer-to-each-other) |
| [`std.files.archive`](archive.md) | read and write ZIP and TAR archives | |
| [`std.system.process`](process.md) | run other programs | [Child processes](../04-expert/10-processes.md) |
| [`std.system.shared`](../04-expert/11-shared-memory.md) | share memory between processes | |
| [`std.concurrent.worker`](worker.md) | run functions in other threads | [Workers](../04-expert/16-workers.md) |
| [`std.language.testing`](testing.md) | make values for tests with parameters | [Testing](../02-intermediate/09-testing.md#property-tests) |
| [`std.language.refinement`](../04-expert/15-refinement-types.md) | read the error of `Port.from(x)`; imported for you | |
| [`std.network.net`](net.md) | look up names, TCP clients and servers | [Async](../04-expert/02-async.md#talking-to-a-server-with-stdnetworknet) |

What needs no import, such as `print` and `len`, is in
[Built-in functions](../01-basics/08-builtins.md).

## Importing

```sigil
import std.numbers.math as math
from std.numbers.math import PI

fn main() -> None:
    print(math.floor(2 * PI))
```

This prints `6`. `import std.numbers.math` looks only in the standard library, and
`import math` only for a `math.sl` of your own. `std` itself is not a module, so
`import std` and `from std import math` are errors. A local folder named `std`
cannot be imported.

## Errors

A call that can fail returns a [`Result`](../03-advanced/03-result.md). Its error
is a record with a `reason` for the program and a `message` for people. The `reason` is a value
of an enum of the module: `IoReason` for an `IoError`, `NetReason` for a `NetError`, and so on.
Test the `reason`; the text of a `message` can change. A `RefinementError` has the name of its
type in place of a reason. A `JsonError`, a `TomlError`, and a `CsvError` have the line and the column of
the text, or the path of a field, and an `EncodingError`, a `BinaryError`, and a `UrlError` the position
of what is wrong. A `UuidError` and a `SettingsError` have only the message.
[Errors of files](../02-intermediate/08-files.md#errors) has an example.

| Error | Modules |
|---|---|
| `IoError` | `std.files.fs`, `std.files.path`, `std.files.io`, `std.files.gzip`, `std.files.digest` |
| `NetError` | `std.network.net` |
| `ProcessError` | `std.system.process` |
| `SharedError` | `std.system.shared` |
| `WorkerError` | `std.concurrent.worker` |
| `MatrixError` | `std.numbers.matrix` |
| `DateError` | `std.chrono.date` |
| `RandomError` | `std.numbers.random` |
| `EncodingError` | `std.formats.encoding` |
| `BinaryError` | `std.formats.binary` |
| `UrlError` | `std.formats.url` |
| `HttpError` | `std.network.http`, `std.network.http_sync` |
| `GzipError` | `std.files.gzip` |
| `ArchiveError` | `std.files.archive` |
| `JsonError` | `std.formats.json` |
| `SettingsError` | `std.system.settings` |
| `UuidError` | `std.formats.uuid` |
| `CsvError` | `std.formats.csv` |
| `SqliteError` | `std.data.sqlite` |
| `TomlError` | `std.formats.toml` |
| `RefinementError` | `std.language.refinement` |

When `main` returns an `IoError`, the program prints `io error [NotFound]: message`,
with the name of the reason, to stderr and exits with status 1. It can also return a
`SharedError`, a `WorkerError`, a `MatrixError`, or a `RandomError`, and an `async main` a
`NetError` or a `ProcessError`; the message then starts with `shared`, `worker`, `matrix`,
`random`, `net`, or `process`. For any other error, such as an `EncodingError`, write
`Result[None, Error]`.

## Reading a signature

Calls marked `async` return a `Task`: `await` or `spawn` them in an `async fn`.
A parameter with `=` has a default, and any argument can be named.

[Language guide](../README.md)

Designed in: [SEP-042: Standard Library Modules](../../proposals/042-standard-library-modules.md), [SEP-061: Errors of the Standard Library](../../proposals/061-errors-of-the-standard-library.md).
