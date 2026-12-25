# `std.numbers.series`: Series of Measurements

**Status: implemented.**

`std.numbers.series` works on values that were measured one after the other: it finds the value between
two of them, the area below them, and a smoother line.

```sigil
import std.numbers.series as series

fn main() -> None:
    let hours = [0.0, 10.0, 20.0]
    let power = [0.0, 100.0, 50.0]
    print(series.interpolate(hours, power, 2.5))                # 25
    print(series.integrate(power, hours))                       # 1250
    print(series.moving_average([1.0, 2.0, 3.0, 6.0], 2))       # [1.5, 2.5, 4.5]
    print(series.convolve([1.0, 2.0, 3.0], [1.0, 1.0]))         # [1, 3, 5, 3]
```

Run [`40-series.sl`](../../../examples/02-intermediate/40-series.sl) for a complete program.

## Points on a line

```text
fn interpolate(x: Numbers, y: Numbers, at: float64 | Numbers, outside: Outside = Outside.Stop) -> as `at`
fn integrate(y: Numbers, x: Option[Numbers] = None, step: float64 = 1.0) -> float64
fn differences(values: Numbers) -> as `values`
```

`Numbers` is the name of the module for a `list[float64]` or a matrix of `float64`, `float32`, `int32`, or
`int8` with one dimension.

- `interpolate` gives the value on the line between the two points beside `at`. `at` is one place
  or many, in any order. Give many in one call: each call looks at all of `x` first.
- The enum `Outside` says what happens beside the first and the last point: `Stop` ends the
  program, and `Nearest` takes the value of that point.
- `integrate` is the area below the lines between the points. Give the places in `x`, or the
  distance between two of them in `step`. Below fewer than two points the area is 0.
- `differences` is each value less the one before it, so there is one less.
- `x` has to grow from each point to the next.

## Many values together

```text
fn moving_average(values: Numbers, window: int64) -> as `values`
fn convolve(values: Numbers, kernel: Numbers, overlap: Overlap = Overlap.Full) -> as `values`
fn correlate(values: Numbers, pattern: Numbers, overlap: Overlap = Overlap.Full) -> as `values`
```

- `moving_average` is the average of each window that is full: `len - window + 1` results. The first
  one belongs to the first `window` values.
- `convolve` spreads each value by the kernel. With a kernel such as `[0.25, 0.5, 0.25]` the line
  becomes smoother.
- `correlate` says how well the pattern fits at each place: the products of the pattern and the
  values below it, added up. A larger result is a better fit.

Outside the values there are zeros. The enum `Overlap` says which results come back, here for `n`
values and `m` in the kernel or the pattern:

| `Overlap` | Results | The first one |
|---|---|---|
| `Full` | `n + m - 1`: all | only the first of the values, and one of the kernel |
| `Same` | `n` | the one at `(m - 1) // 2` of `Full`, so the middle of the kernel is on the first value |
| `Valid` | `n - m + 1` | the first where the whole kernel fits. The kernel cannot be longer than the values |

The first result of `correlate` with `Full` is for the pattern `m - 1` places before the start, and
each next one a place later. With `Valid`, the index of a result is the place where the pattern
starts.

## Which numbers

- A list gives a list, and a matrix gives a `Matrix[float64]`. For `interpolate`, `at` decides, and one
  number gives one number. The compiler knows which one it is. When the argument is a
  `Union[list[float64], Matrix[float64]]`, or the function is used as a value, the result is a
  `Union` too.
- Integers become `float64`, and a `list[int64]` is an error of the compiler, as in
  [`std.numbers.stats`](stats.md#which-numbers).
- Two lengths that differ, points that do not grow, a window larger than the values, and a matrix
  with more than one dimension are mistakes in the program, and end it. For the rows of a matrix,
  use a loop.
- A NaN among the values makes the results that use it a NaN, and no other one.

[Standard library](../README.md)

Designed in: [SEP-088: Series of Measurements](../../../proposals/088-series-of-measurements.md).
