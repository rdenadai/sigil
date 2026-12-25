# `std.numbers.math`: Mathematics

**Status: implemented.**

`std.numbers.math` holds constants, roots, powers, rounding, logarithms, and
trigonometry:

```sigil
import std.numbers.math as math
from std.numbers.math import PI, sqrt

fn main() -> None:
    print(math.clamp(x=7, low=0, high=5))
    print(sqrt(16))
    print(math.hypot(3, 4))
    print(math.degrees(math.atan2(y=1, x=1)))
    print(math.sin(PI / 2))
```

This prints `5`, `4`, `5`, `45`, and `1`. Run
[`12b-standard-math.sl`](../../../examples/02-intermediate/12b-standard-math.sl)
for a complete program.

## Numbers

Every parameter is `float64`, and so is every result but those of `is_nan` and
`is_finite`. Arguments widen under the usual call rules, so `math.sqrt(9)` and a
`float32` argument both work. Cast the result to get another type:
`int32(math.floor(x))`.

## Contents

```text
const PI: float64
const TAU: float64
const E: float64
const INFINITY: float64
const NAN: float64

fn sqrt(x: float64) -> float64
fn cbrt(x: float64) -> float64
fn hypot(x: float64, y: float64) -> float64
fn pow(x: float64, y: float64) -> float64

fn floor(x: float64) -> float64
fn ceil(x: float64) -> float64
fn trunc(x: float64) -> float64
fn round(x: float64) -> float64

fn exp(x: float64) -> float64
fn log(x: float64) -> float64
fn log2(x: float64) -> float64
fn log10(x: float64) -> float64

fn sin(x: float64) -> float64
fn cos(x: float64) -> float64
fn tan(x: float64) -> float64
fn asin(x: float64) -> float64
fn acos(x: float64) -> float64
fn atan(x: float64) -> float64
fn atan2(y: float64, x: float64) -> float64
fn radians(x: float64) -> float64
fn degrees(x: float64) -> float64

fn clamp(x: float64, low: float64, high: float64) -> float64
fn is_nan(x: float64) -> bool
fn is_finite(x: float64) -> bool
```

- `INFINITY` is above every other number, and `-INFINITY` below, so they are good first values for
  the smallest and the largest of a list.
- `NAN` stands for no number. It is not equal to anything, not even to itself: ask with
  `is_nan(x)`.
- The trigonometric functions use radians. `radians` and `degrees` convert.
- `log` is the natural logarithm.
- `round` sends ties to the even integer: `round(2.5)` is `2`.
- `hypot` avoids the overflow of `sqrt(x*x + y*y)`.
- `atan2(y, x)` uses the signs of both arguments, so its result is between
  `-PI` and `PI`.
- `clamp` aborts when `low > high` or a bound is NaN.

The functions are ordinary values. They take named arguments, can be stored
as a `Callable`, and work in `transform` and after `|>`.

## Errors and special values

Only `clamp` can abort the program. Elsewhere invalid arguments follow IEEE 754:
NaN in gives NaN out; `sqrt(-1)` and `log(-1)` are NaN; `log(0)` is negative infinity;
`exp(1000)` is infinity; `pow(x, 0)` is `1`, even for NaN.

`sqrt` and the rounding functions give the same result on every platform. The
others come from the platform's C library, and their last digits can differ,
so compare them with a tolerance.

The names of the C library stay hidden. A program can define its own `atan2`
or `sin` next to `import std.numbers.math`.

[Standard library](../README.md)

Designed in: [SEP-042: Standard Library Modules](../../../proposals/042-standard-library-modules.md).
