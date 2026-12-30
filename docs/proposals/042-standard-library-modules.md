---
sep: 042
status: implemented
proposed: 2026-12-16
approved: 2026-12-17
implemented: 2026-12-18
superseded-by:
categories: [fundamentals, toolchain]
depends-on: [013]
related: [039]
---
# Standard Library Modules

> **Status:** implemented. The compiler resolves the `std` root and ships every
> constant, helper, and native function of `std.numbers.math` below. Other SEPs define
> the other modules; see [Shipped modules](#shipped-modules).

**Guide:** [Standard Library](../lang/std/README.md), [`std.numbers.math`](../lang/std/numbers/math.md). **Example:** [`12b-standard-math.sl`](../examples/02-intermediate/12b-standard-math.sl).

## Motivation

A Sigil function can live in two places today: the compiler, as a builtin, or
a `.sl` file next to the program. Some code fits neither. Square roots need
LLVM, so a user cannot write them well, but a global builtin for each math
function would take names such as `log` and `floor` from every program. Each
new builtin also changes the analyzer and the codegen.

[SEP-040](040-concurrent-executor-and-async-io.md) has the same need. It
specifies `std.files.io` and `std.network.net` in detail, but not how the compiler finds a
module that the user did not write.

This SEP defines:

1. how the compiler finds and compiles the modules it ships;
2. how such a module offers functions that cannot be written in Sigil;
3. the first module, `std.numbers.math`.

It does not define a package manager ([SEP-039](039-package-manager.md)),
calls to external C code ([SEP-038](038-ffi.md)), or the content of `std.files.io`
and `std.network.net` (SEP-040).

## What belongs in `std`

| Place | Use it for | Examples |
|---|---|---|
| Builtin function or type method | Features that need the internal layout of a type, or that almost every program uses | `print`, `len`, `list.append` |
| Native function of a `std` module | Features that need LLVM or the operating system | `math.sqrt`, `io.read_line` |
| Sigil code in a `std` module | Everything else | `math.clamp` |

Prefer the last row. Code written in Sigil keeps the compiler small, and its
users can read it.

A new module needs an accepted SEP, code, and tests, and lands with all three.
Empty modules are not added to reserve a name.

### Domains

Every module is in a domain, and its import names it: `import std.formats.json as json`.

| Domain | What belongs there |
|---|---|
| `std.language` | what the language itself works with |
| `std.numbers` | computing with numbers |
| `std.data` | structures that hold data, in memory or in a file |
| `std.formats` | text and bytes as other programs write them |
| `std.files` | files, and what is done to their content |
| `std.system` | the program, other programs, and their machine |
| `std.chrono` | time and dates |
| `std.concurrent` | work that runs at the same time |
| `std.network` | connections, and the protocols over them |

A domain is not a module. It has no names of its own, and its import is an error that lists its
modules. `chrono` and `concurrent` have these names so that no module repeats its domain, as in
`std.time.time`.

The SEP of a new module says its domain: the one that says what the module is for, not how it
works. `sqlite` is in `data` and not in `files`. A new domain needs two modules that fit nowhere
else. The code in C and the guide pages are in folders with the same names.

### Shipped modules

| Module | Contract |
|---|---|
| `std.language.testing` | [SEP-054](054-property-based-testing.md) |
| `std.language.refinement` | [SEP-048](048-refinement-types.md) |
| `std.language.weak` | [SEP-092](092-weak-references.md) |
| `std.numbers.math` | this SEP |
| `std.numbers.random` | [SEP-060](060-time-and-random.md) |
| `std.numbers.matrix` | [SEP-059](059-numeric-matrices.md) |
| `std.numbers.linalg` | [SEP-089](089-linear-algebra.md) |
| `std.numbers.stats` | [SEP-087](087-statistics.md) |
| `std.numbers.series` | [SEP-088](088-series-of-measurements.md) |
| `std.numbers.cluster` | [SEP-090](090-neighbors-and-clusters.md) |
| `std.numbers.fuzzy` | [SEP-091](091-fuzzy-logic.md) |
| `std.data.collections` | [SEP-053](053-persistent-collections.md), [SEP-080](080-more-collections.md) |
| `std.data.sqlite` | [SEP-078](078-sqlite.md) |
| `std.formats.json` | [SEP-063](063-json.md) |
| `std.formats.toml` | [SEP-065](065-toml.md) |
| `std.formats.csv` | [SEP-066](066-csv.md) |
| `std.formats.url` | [SEP-081](081-urls.md) |
| `std.formats.regex` | [SEP-073](073-regular-expressions.md) |
| `std.formats.encoding` | [SEP-062](062-binary-and-text-encodings.md) |
| `std.formats.binary` | [SEP-085](085-binary-data.md) |
| `std.formats.uuid` | [SEP-074](074-uuids.md) |
| `std.files.fs` | [SEP-056](056-files-and-io-buffers.md) |
| `std.files.path` | [SEP-056](056-files-and-io-buffers.md) |
| `std.files.io` | [SEP-040](040-concurrent-executor-and-async-io.md); buffers and standard streams in [SEP-056](056-files-and-io-buffers.md) |
| `std.files.gzip` | [SEP-076](076-gzip.md) |
| `std.files.archive` | [SEP-077](077-archives.md) |
| `std.files.digest` | [SEP-084](084-digests-and-passwords.md) |
| `std.system.env` | [SEP-057](057-program-arguments-and-environment.md) |
| `std.system.settings` | [SEP-075](075-settings.md) |
| `std.system.log` | [SEP-083](083-logging.md) |
| `std.system.process` | [SEP-044](044-process.md) |
| `std.system.shared` | [SEP-044](044-process.md) |
| `std.chrono.time` | [SEP-060](060-time-and-random.md) |
| `std.chrono.date` | [SEP-067](067-dates.md) |
| `std.concurrent.tasks` | [SEP-093](093-groups-of-tasks.md) |
| `std.concurrent.worker` | [SEP-045](045-workers-and-isolates.md) |
| `std.network.net` | [SEP-040](040-concurrent-executor-and-async-io.md), [SEP-064](064-tcp-servers.md), [SEP-072](072-tls.md) |
| `std.network.http` | [SEP-082](082-http.md) |
| `std.network.http_sync` | [SEP-082](082-http.md) |

## Using a module

The grammar does not change. `std` modules use the imports of
[SEP-013](013-modules.md), including aliases and re-exports:

```sigil
import std.numbers.math as math
from std.numbers.math import sqrt, PI

fn main() -> None:
    print(math.floor(2.7))          # 2
    print(sqrt(16) * PI)            # 12.566370614359172
    print(math.clamp(x=7, low=0, high=5))   # 5
```

| Form | Result |
|---|---|
| `import std.numbers.math` | binds `std.numbers.math` |
| `import std.numbers.math as math` | binds `math` |
| `from std.numbers.math import sqrt as root` | binds `root` |
| `import std` | error: `std` is not a module |
| `import std.numbers` | error: `std.numbers` is a domain, not a module |
| `from std import math` | error: `std` is not a module; `from` imports names, not modules |
| `import math` | loads the local `math.sl`, as today |

## Finding a module

### The reserved root

`std` is a reserved module root. A module path whose first part is `std` is
looked up only among the modules shipped with the compiler. Every other path
is looked up only in the directory of the entry file. The compiler never tries
one place after the other, so adding a `std` module cannot change the meaning
of an existing import.

A local `std` folder can no longer supply imports. Rename it if its modules
need to be imported. When an import fails and the local file exists, the
error says so:

```text
error[E0387]: unknown standard module 'std.tools'; local 'std/tools.sl'
is not searched because 'std' is reserved
```

For any other unknown name, the error lists the modules that exist: those of the domain, or all
of them when the domain is unknown too.

```text
error[E0387]: unknown standard module 'std.numbers.maths'; available: std.numbers.cluster, std.numbers.fuzzy, std.numbers.linalg, std.numbers.math, std.numbers.matrix, std.numbers.random, std.numbers.series, std.numbers.stats
error[E0387]: 'std.chrono' is a domain, not a module; available: std.chrono.date, std.chrono.time
```

`std` is reserved only as the first part of a module path. `app.std.tools`,
a variable named `std`, and an entry file named `std.sl` stay valid. A module
that binds the name `std` twice, with `import std.numbers.math` and `let std = 1`,
gets the conflict error that exists today.

### Rules

- Every module needs an explicit import. Nothing is added to the prelude.
- A `std` module may import other `std` modules. It cannot import local ones.
- `std` modules cannot declare `main`.
- Their files count toward the limits of SEP-013: 256 files and 100 MiB in
  total, 10 MiB each.
- Cycles among `std` modules are errors, like any other cycle.
- The module set is fixed for each compiler version. There is no search path,
  environment variable, or option that changes it.

## Anatomy of a module

### Source files

Each module is one file in the folder of its domain under `src/std/`, shipped with the compiler:

```text
src/std/
  language/
    testing.sl      std.language.testing
    refinement.sl   std.language.refinement
    weak.sl         std.language.weak
  numbers/
    math.sl         std.numbers.math
    random.sl       std.numbers.random
    matrix.sl       std.numbers.matrix
    linalg.sl       std.numbers.linalg
    stats.sl        std.numbers.stats
    series.sl       std.numbers.series
    cluster.sl      std.numbers.cluster
    fuzzy.sl        std.numbers.fuzzy
  data/
    collections.sl  std.data.collections
    sqlite.sl       std.data.sqlite
  formats/
    json.sl         std.formats.json
    toml.sl         std.formats.toml
    csv.sl          std.formats.csv
    url.sl          std.formats.url
    regex.sl        std.formats.regex
    encoding.sl     std.formats.encoding
    binary.sl       std.formats.binary
    uuid.sl         std.formats.uuid
  files/
    fs.sl           std.files.fs
    path.sl         std.files.path
    io.sl           std.files.io
    gzip.sl         std.files.gzip
    archive.sl      std.files.archive
    digest.sl       std.files.digest
  system/
    env.sl          std.system.env
    settings.sl     std.system.settings
    log.sl          std.system.log
    process.sl      std.system.process
    shared.sl       std.system.shared
  chrono/
    time.sl         std.chrono.time
    date.sl         std.chrono.date
  concurrent/
    tasks.sl        std.concurrent.tasks
    worker.sl       std.concurrent.worker
  network/
    net.sl          std.network.net
    http.sl         std.network.http
    http_sync.sl    std.network.http_sync
```

A module that is too large for one file has a folder of its name with the rest: `chrono/date/zones.sl` is
`std.chrono.date.zones`. Only `std` modules can import these parts, and `std.formats.document`, which
several formats share. For a program they do not exist. `std.language.core` has the names that every
module sees without an import ([SEP-058](058-core-protocols.md)).

Every module has a `.sl` file, even when most of its functions are native.
The file declares its identity with `module std.numbers.math` and exports names with
`export`. Declarations without `export` are private, as in any module.

The files are ordinary Sigil. They get no extra syntax and no special rights,
except that the native functions of their own module are in scope.

### Native functions

A native function has no Sigil body. The compiler describes it in a table,
keyed by module and name:

| Field | Meaning | `math.atan2` |
|---|---|---|
| module, name | identity | `std.numbers.math`, `atan2` |
| parameters | names and types, in order | `y: float64, x: float64` |
| return type | a Sigil type | `float64` |
| effects | as in a function signature | none |
| lowering | LLVM intrinsic, or C symbol | C symbol `atan2` |

The rules are:

- A native function is an export of its module, next to the exports of the
  `.sl` file. A name in both places is an error in the compiler, caught by a
  test. An entry marked `private` is visible only inside its own `.sl` file,
  so a Sigil wrapper can add defaults to it ([SEP-044](044-process.md)).
- It behaves like any other function. It accepts named arguments, can be
  passed as a `Callable`, works in `transform` and after `|>`, and can be
  re-exported.
- To pass one as a value, the compiler emits a small function that uses the
  normal calling convention. A direct call uses the lowering itself.
- Its result is not a compile-time constant, so it cannot be an array length.
- A native function cannot have default values or type parameters. The one
  exception: `std.concurrent.worker` natives take type parameters, and their lowering
  receives a description of each type argument
  ([SEP-045](045-workers-and-isolates.md)).
- A C function that returns a list gets the type-ops descriptor of the elements
  as an extra last argument.
- The C symbol is never visible to the program. A user function named `atan2`
  must not collide with it when the program links.

User code cannot add entries to the table or declare native functions.

### Types

A module exports records, classes, and protocols with normal Sigil
declarations. `IoError` in `std.files.io` is a plain record in `io.sl`. Types that
hold a system resource, such as `TcpStream`, need a compiler-owned type;
SEP-040 defines those. The table lists them next to the native functions, so
they are imported, renamed, and re-exported like any other name, but the type
name has no value and no constructor.

**A parameter with a few fixed values takes an `enum`, not a text:**
`stats.distance(a, b, kind=Distance.Manhattan)`. The compiler finds a wrong name,
an editor can list the right ones, and a `match` on the value has to handle each.
The parameter has a default where one value is the usual one. A text stays for
what is open, such as a pattern, a delimiter, or the name of a time zone.

## Compiling and linking

1. **Loading.** The module graph has two roots: the entry directory and
   `src/std/`. Each file is validated against its own root, with the checks
   that exist today for symlinks, regular files, and changes while reading.
2. **Analysis.** A `std` module is analyzed like a local one, but only with the functions and classes
   whose names the program reaches: a program does not pay for the others. Its native
   functions are added to its scope and its exports first.
3. **Code generation.** Each module produces its own LLVM module, and the
   linker step joins them, as today. Only modules that the program imports are
   loaded, so a program without `std` imports compiles to the same output as
   before.
4. **Initialization.** Exported values are initialized once, in dependency
   order, before `main`.
5. **Linking.** Some native functions call the C math library. On Linux the
   link command gains `-lm`. macOS and Windows have these functions in their
   default C library.

`--check` reads the files in `src/std/` and writes nothing, so the editor can
use it on every keystroke.

### Diagnostics

An error inside a shipped file shows `<std>/numbers/math.sl` as its file name. The
name cannot be confused with a local `std/numbers/math.sl`, and it does not reveal the
installation folder. Such an error is a compiler bug.

Errors in the user's call point at the call, with the Sigil signature:

```text
error[E0300]: Cannot assign float64 to float32
  --> main.sl:4:8
```

### Compatibility

- Adding a name to a module does not break programs, because every imported
  name is written in the source.
- Removing a name, changing a signature, or changing a documented result needs
  a new SEP.

## `std.numbers.math`

All parameters and numeric results are `float64`.

### Numeric types

Arguments follow the normal widening rules of a call:

```sigil
let i: int32 = 9
let f: float32 = 0.1
let root: float64 = math.sqrt(i)                 # int32 widens
let narrow: float32 = float32(math.sqrt(f))      # the result needs a cast
```

- Literals are exact: `0.1` is read as `float64`.
- A `float32` variable keeps the rounding it already has.
- An `int64` beyond 2^53 can lose precision.
- `string`, `bool`, and `complex` arguments are analyzer errors.

### Constants

Written in Sigil. The first three are the `float64` nearest to the real value.

| Name | Value |
|---|---|
| `PI` | `3.141592653589793` |
| `TAU` | `6.283185307179586` |
| `E` | `2.718281828459045` |
| `INFINITY` | infinity |
| `NAN` | NaN |

### Roots and powers

| Function | Lowering | Notes |
|---|---|---|
| `sqrt(x)` | `llvm.sqrt.f64` | correctly rounded |
| `cbrt(x)` | C `cbrt` | accepts negative values |
| `hypot(x, y)` | C `hypot` | `sqrt(x*x + y*y)` without overflow in between |
| `pow(x, y)` | `llvm.pow.f64` | see below |

The `**` operator already lowers floating-point powers to `llvm.pow`. The
`pow` function uses the same lowering with the `float64` signature of this module.

### Rounding

| Function | Lowering | `2.5` | `-2.5` |
|---|---|---|---|
| `floor(x)` | `llvm.floor.f64` | `2` | `-3` |
| `ceil(x)` | `llvm.ceil.f64` | `3` | `-2` |
| `trunc(x)` | `llvm.trunc.f64` | `2` | `-2` |
| `round(x)` | `llvm.rint.f64` | `2` | `-2` |

`round` sends ties to the even integer, so `round(0.5)` is `0` and
`round(1.5)` is `2`. It uses `rint` because `roundeven` is missing from some C
libraries. `rint` gives the same result in the default rounding mode, which
Sigil never changes.

The result is `float64`. Use a cast to get an integer: `int32(math.floor(x))`.

### Exponentials and logarithms

| Function | Lowering |
|---|---|
| `exp(x)` | `llvm.exp.f64` |
| `log(x)`, natural logarithm | `llvm.log.f64` |
| `log2(x)` | `llvm.log2.f64` |
| `log10(x)` | `llvm.log10.f64` |

### Trigonometry

Angles are in radians.

| Function | Lowering | Result range |
|---|---|---|
| `sin(x)`, `cos(x)` | `llvm.sin.f64`, `llvm.cos.f64` | -1 to 1 |
| `tan(x)` | C `tan` | any |
| `asin(x)` | C `asin` | -PI/2 to PI/2 |
| `acos(x)` | C `acos` | 0 to PI |
| `atan(x)` | C `atan` | -PI/2 to PI/2 |
| `atan2(y, x)` | C `atan2` | -PI to PI, using the signs of both arguments |

### Helpers

Written in Sigil:

| Function | Result |
|---|---|
| `is_nan(x)` | `true` only for NaN |
| `is_finite(x)` | `false` for NaN and both infinities |
| `clamp(x, low, high)` | `x` limited to the range |
| `radians(x)` | degrees to radians |
| `degrees(x)` | radians to degrees |

`clamp` asserts that `low <= high`, so it aborts when the bounds are reversed
or NaN. When `x` is NaN, the result is NaN.

### Special values

Invalid arguments follow IEEE 754. They never abort the program.

| Call | Result |
|---|---|
| any one-argument native function, with NaN | NaN |
| `sqrt(-1)`, `log(-1)`, `asin(2)`, `acos(2)` | NaN |
| `log(0)`, `log2(0)`, `log10(0)` | negative infinity |
| `exp(1000)` | infinity |
| `sin`, `cos`, or `tan` of an infinity | NaN |
| `floor`, `ceil`, `trunc`, or `round` of an infinity | the same infinity |
| `sqrt` of `-0.0`, and rounding to zero from below | `-0.0` |
| `pow(x, 0)`, including NaN as `x` | `1` |
| `pow` of a negative number to a fraction | NaN |
| `atan2(0, 0)` | `0` |

### Precision

`sqrt`, `floor`, `ceil`, `trunc`, and `round` give the same result on every
platform. The other native functions come from the C library of the platform,
and their last digits can differ. Tests must compare those with a tolerance.

### Source of the Sigil part

This is the shipped [`src/std/numbers/math.sl`](../../src/std/numbers/math.sl). See the
[runnable example](../examples/02-intermediate/12b-standard-math.sl) for imports
and calls:

```sigil
module std.numbers.math

export const PI: float64 = 3.141592653589793
export const TAU: float64 = 6.283185307179586
export const INFINITY: float64 = 2.0 * 1.7976931348623157e308
export const NAN: float64 = INFINITY - INFINITY
export const E: float64 = 2.718281828459045

export fn is_nan(x: float64) -> bool:
    return not (x == x)

export fn is_finite(x: float64) -> bool:
    return (x - x) == float64(0)

export fn clamp(x: float64, low: float64, high: float64) -> float64:
    assert(low <= high)
    if x < low:
        return low
    if x > high:
        return high
    return x

export fn radians(x: float64) -> float64:
    return x * (PI / float64(180))

export fn degrees(x: float64) -> float64:
    return x * (float64(180) / PI)
```

### Not included

`abs`, `min`, and `max` stay builtins. Random numbers are in `std.numbers.random`
([SEP-060](060-time-and-random.md)). Integer math such as `gcd`, hyperbolic
functions, complex functions, and statistics are left for later proposals.

## `std.files.io` and `std.network.net`

SEP-040 owns these modules. This SEP gives them:

- the reserved root and the lookup rule;
- a `.sl` file each, with the plain records `IoError` and `NetError`
  ([SEP-061](061-errors-of-the-standard-library.md));
- native functions whose table entries return `Task` values and carry no
  effect set: awaiting one needs no handler (SEP-040).

`std.files.io` ships with `read_line`, `IoReason`, and `IoError`; `std.network.net` ships with `resolve`, `connect`, `read`, `write`, `close`,
`NetReason`, `NetError`, and `TcpStream`, and the servers of
[SEP-064](064-tcp-servers.md). A native that waits returns a Task made in C, and
a program that uses one links libuv (SEP-040).
[SEP-056](056-files-and-io-buffers.md) adds files and buffers.

They also need SEP-023 tasks and the native executor. `std.numbers.math` needs neither,
so it can land first and test the import mechanism on its own.

## Implementation plan

Each step is one pull request with its tests.

1. **Lookup.** Add the second root, the reserved name, the error messages, and
   the `<std>/` file names. Ship `math.sl` with the Sigil part only.
   Tests: every row of the import table, a local `std` folder, `import math`
   beside `std.numbers.math`, a local re-export, `--check` without file writes, and
   the file and size limits.
2. **Native functions.** Add the table and `sqrt`, `floor`, `ceil`, `trunc`,
   and `round`. Tests: direct calls, named arguments, use as a `Callable`, in
   `transform`, after `|>`, inside effect clauses, and through re-exports.
3. **C library functions.** Add `-lm` on Linux and the remaining functions.
   Tests: one known value and every special value for each function, plus a
   user function named like a C symbol.
4. **Documentation.** Add a guide page under `docs/lang/` and a runnable
   program under `docs/examples/`. Update SEP-013 and set this SEP to
   `implemented`.

It is complete when the import table and every `std.numbers.math` table above have
native tests, and programs without `std` imports declare no `std` symbols.

## Alternatives considered

- **Global builtins for math:** takes common names from user programs, and
  the prelude grows with every addition.
- **Methods on numbers, such as `x.sqrt()`:** leaves no place for `PI` or
  `atan2`, and does not help `std.files.io`.
- **Local files first, then `std`:** a local `std` folder could silently
  replace a shipped module.
- **`std` without a prefix, as `import math`:** every new module could hide or
  break a local file with the same name.
- **A `native fn` declaration in the `.sl` file:** makes the signature visible
  in the source, but adds syntax that only the compiler may use. SEP-038 can
  offer a general form later, and the table can then move into the files.
- **Modules written in Python inside the compiler:** hides the code from the
  language's users and does not test Sigil itself.
- **Separate `float32` versions:** avoid a cast of the result, but double the
  module. They can be added later without breaking programs.
- **Integer results from `floor`, `ceil`, `trunc`, and `round`:** a large
  `float64` does not fit in an integer.
- **One module per builtin type, such as `std.list`:** duplicates methods that
  the compiler already provides.

## Resolved questions

None.

## See also

- [Builtins](008-builtins.md)
- [Modules](013-modules.md)
- [Foreign Function Interface](038-ffi.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)

## Revision history

### Update — 2026-12-28

- Connected the standard library layout to imports and package management.

### Update — 2026-12-30

- Renamed the section of settled questions.
