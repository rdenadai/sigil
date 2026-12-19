# Standard Math

**Status: implemented.** See
[SEP-042](../../proposals/042-standard-library-modules.md).

`std.math` is the first module shipped with the compiler. It holds math
constants, a few helpers, and functions that need LLVM or the C math library.
Import it explicitly, like any other module:

```sigil
import std.math as math
from std.math import PI, sqrt

fn main() -> None:
    print(math.clamp(x=7, low=0, high=5))
    print(sqrt(16))
    print(math.hypot(3, 4))
    print(math.degrees(math.atan2(y=1, x=1)))
    print(math.sin(PI / 2))
```

Run [`12b-standard-math.sl`](../../examples/02-intermediate/12b-standard-math.sl)
for a complete program.

## Imports

`std` is a reserved first part of a module path. `import std.math` looks only
in the compiler's standard library, and `import math` still loads a local
`math.sl`. A local `std/` folder cannot supply imports, so rename it if you
import its modules. `std` itself is not a module: `import std` and
`from std import math` are errors. Aliases and re-exports work as in
[Modules and imports](05-modules.md).

## Numbers

Every parameter and result is `float64`. Arguments widen under the usual call
rules, so `math.sqrt(9)` and a `float32` argument both work. Cast the result
to get another type: `int32(math.floor(x))`.

## Contents

| Group | Names |
|---|---|
| Constants | `PI`, `TAU`, `E` |
| Roots and powers | `sqrt(x)`, `cbrt(x)`, `hypot(x, y)`, `pow(x, y)` |
| Rounding | `floor(x)`, `ceil(x)`, `trunc(x)`, `round(x)` |
| Exponentials and logarithms | `exp(x)`, `log(x)`, `log2(x)`, `log10(x)` |
| Trigonometry, in radians | `sin(x)`, `cos(x)`, `tan(x)`, `asin(x)`, `acos(x)`, `atan(x)`, `atan2(y, x)` |
| Helpers | `is_nan(x)`, `is_finite(x)`, `clamp(x, low, high)`, `radians(x)`, `degrees(x)` |

- `round` sends ties to the even integer: `round(2.5)` is `2`.
- `hypot` avoids the overflow of `sqrt(x*x + y*y)`.
- `atan2(y, x)` uses the signs of both arguments, so its result is between
  `-PI` and `PI`.
- `clamp` aborts when `low > high` or a bound is NaN.

The functions are ordinary values. They take named arguments, can be stored
as a `Callable`, and work in `transform` and after `|>`.

## Special values

Invalid arguments follow IEEE 754 and never abort the program. NaN in gives
NaN out; `sqrt(-1)` and `log(-1)` are NaN; `log(0)` is negative infinity;
`exp(1000)` is infinity; `pow(x, 0)` is `1`, even for NaN.

`sqrt` and the rounding functions give the same result on every platform. The
others come from the platform's C library, and their last digits can differ,
so compare them with a tolerance.

The names of the C library stay hidden. A program can define its own `atan2`
or `sin` next to `import std.math`.

`std.io` holds timers and line input for
[async code](../04-expert/02-async.md). `std.net` is planned in
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md) and is not
available yet.

[Previous: Pattern matching](07-match.md) | [Intermediate](README.md) | Next: [Testing](09-testing.md)
