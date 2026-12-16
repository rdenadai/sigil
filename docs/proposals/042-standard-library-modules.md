---
sep: 042
status: proposed
proposed: 2026-12-16
approved:
implemented:
superseded-by:
---
# Standard Library Modules

> **Status:** proposed. The compiler cannot import any `std` module today.

## Motivation

Sigil has builtin functions and builtin types, but no place for code that
every program may need and only some programs use. Square roots and `PI` are
the first examples. Making each one a global builtin would fill the prelude
with names, and every addition would change the analyzer and the codegen.

This SEP defines how the compiler finds the modules it ships, and specifies
the first one, `std.math`. It also provides the import rule that `std.io` and
`std.net` need in [SEP-040](040-concurrent-executor-and-async-io.md).

## Where a feature belongs

| Place | Use it for | Examples |
|---|---|---|
| Builtin function or type method | Features that need the internal layout of a type, or that almost every program uses | `print`, `len`, `list.append` |
| Native `std` function | Features that need LLVM or the operating system | `math.sqrt`, `io.sleep` |
| Sigil code in `std` | Everything else | `math.clamp` |

Prefer the last row. Code written in Sigil keeps the compiler small and is
readable by the people who use it.

A module enters `std` together with its specification, code, and tests. Empty
modules are not added to reserve a name.

## Syntax

The grammar does not change. `std` modules use the imports of
[SEP-013](013-modules.md):

```sigil
import std.math as math
from std.math import sqrt, PI

fn main() -> None:
    print(math.floor(2.7))
    print(sqrt(16.0) * PI)
```

## Semantics

### Resolution

- `std` is a reserved module root. `std.math` always means the module shipped
  with the compiler.
- A `std.sl` file or `std` folder in the entry directory is never searched.
  Such a folder works today, so programs that have one must rename it. When an
  import names an unknown `std` module, the error lists the available ones.
- Only the root is reserved. `import math` still loads the local `math.sl`.
- Every `std` module needs an explicit import. Nothing is added to the prelude.
- A `std` module can import other `std` modules, but not local modules.
- `std` modules count toward the limits on files and source size in SEP-013.
- `--check` reads the shipped files and writes nothing.

### Source and compilation

The source files live in `src/std/` and are part of the compiler package. The
module loader reads them with the same validation as local files. Only modules
that the program imports are compiled, so an unused module costs nothing.

Diagnostics show these files as `std/math.sl`, not as an installation path.

### Native functions

A native function has no Sigil body. The compiler keeps a table of the native
functions of each `std` module, with their signatures and lowering. The module
exports them next to the declarations in its `.sl` file. A name cannot appear
in both places.

User code cannot declare native functions. Calling external C code belongs to
[SEP-038](038-ffi.md).

## `std.math`

All values are `float64`. The usual widening rules accept `float32` and integer
arguments. An `int64` beyond 2^53 can lose precision, as in any other call.

| Export | Kind | Notes |
|---|---|---|
| `PI`, `TAU`, `E` | Sigil | nearest `float64` value |
| `sqrt(x)` | native | correctly rounded |
| `floor(x)`, `ceil(x)`, `trunc(x)` | native | return `float64` |
| `round(x)` | native | ties go to the even integer |
| `exp(x)`, `log(x)`, `log2(x)`, `log10(x)` | native | `log` is the natural logarithm |
| `sin(x)`, `cos(x)`, `tan(x)` | native | radians |
| `asin(x)`, `acos(x)`, `atan(x)`, `atan2(y, x)` | native | radians |
| `is_nan(x)`, `is_finite(x)` | Sigil | return `bool` |
| `clamp(x, low, high)` | Sigil | asserts that `low` does not exceed `high` |
| `radians(x)`, `degrees(x)` | Sigil | convert between degrees and radians |

Invalid arguments follow IEEE 754 and do not trap: `sqrt(-1.0)` is NaN and
`log(0.0)` is negative infinity.

The exponential, logarithmic, and trigonometric functions come from the C math
library of the platform. Their last digits can differ between platforms.

`abs`, `min`, `max`, and the `**` operator stay where they are.

## Alternatives considered

- **Global builtins for math:** takes common names such as `log` and `floor`
  from user programs.
- **Methods on numbers, such as `x.sqrt()`:** gives no place for `PI` or
  `atan2`, and does not help `std.io`.
- **Searching an installation folder for any import:** a new `std` module
  could silently replace or hide a local one.
- **Separate `float32` versions:** they would avoid a cast of the result, but
  double the module. They can be added later without breaking programs.
- **Integer results from `floor`, `ceil`, `trunc`, and `round`:** a large
  `float64` does not fit in an integer. Callers that need one use a cast.
- **One module per builtin type, such as `std.list`:** duplicates methods that
  the compiler already provides.

## Open questions

None.

## See also

- [Builtins](008-builtins.md)
- [Modules](013-modules.md)
- [Foreign Function Interface](038-ffi.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
