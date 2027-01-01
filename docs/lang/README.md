# Sigil Language Guide

Sigil is a statically typed language with blocks by indentation, as in Python,
that compiles to native code.

- **New here?** [Getting started](getting-started.md) installs Sigil, runs a
  program, and makes a small project with a test.
- **Want to build something?** The [temperature monitor](temperature-monitor.md)
  grows from one `if` to a sensor report in three runnable stages.
- **Looking for a feature?** The [feature index](features.md) lists each one with
  its page, SEP, example, and status.

## Learn the Language

Read the chapters in order, or open a page when you need it. Each page links the
programs that show its feature, and ends with the SEPs that specify it.

### [Basics](01-basics/README.md)

Enough for a small command-line program.

- [Source layout and comments](01-basics/01-layout.md)
- [Bindings and assignment](01-basics/02-bindings.md)
- [Values and primitive types](01-basics/03-values.md)
- [Strings and interpolation](01-basics/04-strings.md)
- [Operators](01-basics/05-operators.md)
- [Control flow](01-basics/06-control-flow.md)
- [Functions and lambdas](01-basics/07-functions.md)
- [Built-in functions](01-basics/08-builtins.md)
- [Cast expressions](01-basics/09-casts.md)

### [Intermediate](02-intermediate/README.md)

Larger programs: collections, classes, modules, files, and tests.

- [Collections](02-intermediate/01-collections.md)
- [Ranges and iteration](02-intermediate/02-ranges.md)
- [Pipe expressions](02-intermediate/03-pipes.md)
- [Classes and inheritance](02-intermediate/04-classes.md)
- [Modules and imports](02-intermediate/05-modules.md)
- [Decorators](02-intermediate/06-decorators.md)
- [Pattern matching](02-intermediate/07-match.md)
- [Files](02-intermediate/08-files.md)
- [Testing](02-intermediate/09-testing.md)
- [Packages](02-intermediate/10-packages.md)
- [Matrices](02-intermediate/11-matrices.md)
- [Dependency injection](02-intermediate/12-injection.md)

### [Advanced](03-advanced/README.md)

Models of data and behavior, and errors as values.

- [Records](03-advanced/01-records.md)
- [Protocols](03-advanced/02-protocols.md)
- [Result and `try`](03-advanced/03-result.md)
- [Junctions](03-advanced/04-junctions.md)
- [Custom numeric literals](03-advanced/05-custom-literals.md)
- [Generics](03-advanced/06-generics.md)
- [Row types](03-advanced/07-row-types.md)
- [Enums](03-advanced/08-enums.md)

### [Expert](04-expert/README.md)

Control over when and how a program runs.

- [Algebraic effects](04-expert/01-effects.md)
- [Async and await](04-expert/02-async.md)
- [Iterators and lazy pipelines](04-expert/07-iterators.md)
- [Generators and yield](04-expert/08-generators.md)
- [C foreign functions](04-expert/09-c-ffi.md)
- [Child processes](04-expert/10-processes.md)
- [Shared memory](04-expert/11-shared-memory.md)
- [Pure functions](04-expert/12-pure-functions.md)
- [Linear and affine variables](04-expert/13-linear-and-affine.md)
- [Contracts](04-expert/14-contracts.md)
- [Refinement types](04-expert/15-refinement-types.md)
- [Workers](04-expert/16-workers.md)
- [Static verification](04-expert/17-static-verification.md)
- [Compile-time values](04-expert/18-comptime.md)
- [Memory safety](04-expert/19-memory-safety.md)
- [Planned features](04-expert/planned.md)

## Look Things Up

### [Standard library](std/README.md)

**Language**

- [`std.language.testing`](std/language/testing.md): generators for property tests
- [`std.language.refinement`](04-expert/15-refinement-types.md): the error of a refinement type
- [`std.language.weak`](std/language/weak.md): references that do not keep an object alive

**Numbers**

- [`std.numbers.math`](std/numbers/math.md): roots, powers, logarithms, and angles
- [`std.numbers.random`](std/numbers/random.md): random numbers and secure bytes
- [`std.numbers.matrix`](std/numbers/matrix.md): create, join, compare, and convert matrices
- [`std.numbers.linalg`](std/numbers/linalg.md): equations, least squares, and the inverse of a matrix
- [`std.numbers.stats`](std/numbers/stats.md): statistics, and distances between points
- [`std.numbers.series`](std/numbers/series.md): interpolation, areas, and convolution of measured values
- [`std.numbers.cluster`](std/numbers/cluster.md): the nearest rows, and groups of rows
- [`std.numbers.fuzzy`](std/numbers/fuzzy.md): rules without exact limits, such as "if it is warm"

**Data**

- [`std.data.collections`](std/data/collections.md): vectors, maps, and sets that keep their old versions, queues, maps in order, and a cache
- [`std.data.sqlite`](std/data/sqlite.md): keep data in a SQLite database

**Formats**

- [`std.formats.json`](std/formats/json.md): read and write JSON as maps and lists
- [`std.formats.toml`](std/formats/toml.md): read and write TOML, the format of configuration files
- [`std.formats.csv`](std/formats/csv.md): read and write CSV
- [`std.formats.url`](std/formats/url.md): read, change, and write URLs
- [`std.formats.regex`](std/formats/regex.md): search a text for a pattern
- [`std.formats.encoding`](std/formats/encoding.md): hex, base64, and UTF-8
- [`std.formats.binary`](std/formats/binary.md): numbers and text in bytes
- [`std.formats.uuid`](std/formats/uuid.md): names for rows and requests

**Files**

- [`std.files.fs`](std/files/fs.md): files and directories
- [`std.files.path`](std/files/path.md): paths as text
- [`std.files.io`](std/files/io.md): open files, buffers, standard streams, and async waits
- [`std.files.gzip`](std/files/gzip.md): compressed data and files
- [`std.files.archive`](std/files/archive.md): ZIP and TAR archives
- [`std.files.digest`](std/files/digest.md): digests, signed messages, and passwords

**System**

- [`std.system.env`](std/system/env.md): program arguments and environment variables
- [`std.system.settings`](std/system/settings.md): the settings of a program as a record
- [`std.system.log`](std/system/log.md): say what a program does, line by line
- [`std.system.process`](std/system/process.md): other programs
- [`std.system.shared`](04-expert/11-shared-memory.md): memory that several processes share

**Time**

- [`std.chrono.time`](std/chrono/time.md): durations, clocks, and waiting
- [`std.chrono.date`](std/chrono/date.md): dates, patterns, and time zones

**Concurrency**

- [`std.concurrent.tasks`](std/concurrent/tasks.md): work that ends together with all the Tasks that it started
- [`std.concurrent.worker`](std/concurrent/worker.md): threads, and channels between them

**Network**

- [`std.network.http`](std/network/http.md): an HTTP client and server, also without async
- [`std.network.ip`](std/network/ip.md): IP addresses and CIDR networks
- [`std.network.net`](std/network/net.md): names, TCP clients and servers

### [Tools](tools/README.md)

- [Every `sigil` command](tools/README.md)
- [Reading compiler errors](tools/errors.md)
- [Formatting](tools/formatting.md)
- [Linting](tools/linting.md)

### More

- [Feature index](features.md)
- [Examples](../examples/README.md)
- [Language proposals](../proposals/README.md), the design of each feature
- [Grammar](../../src/parser/sigil.ebnf)

## Status

Each page says how far its feature is:

- **Implemented**: it works. A page names the platforms when it does not work on
  all of them.
- **Partial**: some of it works; the page says what is missing.
- **Reserved**: it is designed, but the compiler refuses it.
- **Proposed**: the design is under discussion.

Sigil is a work in progress. Syntax and behavior can change between releases.
