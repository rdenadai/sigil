# `std.numbers.stats`: Statistics and Distances

**Status: implemented.**

`std.numbers.stats` says what a row of numbers looks like, how two rows move together, and how far two
points are apart.

```sigil
import std.numbers.stats as stats
from std.numbers.stats import Distance

fn main() -> None:
    let times = [12.0, 15.0, 11.0, 90.0]
    print(stats.mean(times))                        # 32
    print(stats.median(times))                      # 13.5
    print(stats.quantile(times, 0.75))              # 33.75
    print(stats.describe(times).max)                # 90

    print(stats.distance([1.0, 2.0], [4.0, 6.0]))                               # 5
    print(stats.distance([1.0, 2.0], [4.0, 6.0], kind=Distance.Manhattan))      # 7
```

Run [`36-statistics.sl`](../../../examples/02-intermediate/36-statistics.sl) for a complete
program.

## One row of numbers

```text
fn mean(values: Numbers) -> float64
fn median(values: Numbers) -> float64
fn quantile(values: Numbers, part: float64) -> float64
fn variance(values: Numbers, sample: bool = false) -> float64
fn deviation(values: Numbers, sample: bool = false) -> float64
fn describe(values: Numbers) -> Summary
```

`Numbers` is the name of the module for a `list[float64]` or a matrix of `float64`, `float32`, `int32`,
`int8`, or `byte`. Every element of a matrix counts, whatever its shape.

- `quantile` is the value below which this part of the values lies: `0.5` is the median, and `0.95`
  leaves the largest 5 percent above it. Between two values it is on the line from one to the
  other.
- `variance` and its square root `deviation` divide by the number of values. With `sample=true`
  they divide by one less, for values that stand for many more.
- `Summary` is a record: `count`, `mean`, `deviation`, `min`, `q1`, `median`, `q3`, and `max`. `q1`
  and `q3` are the quantiles for 0.25 and 0.75, and `deviation` is the one of all values.

## Two rows of numbers

```text
fn covariance(x: Numbers, y: Numbers, sample: bool = false) -> float64
fn correlation(x: Numbers, y: Numbers) -> float64
```

`correlation` goes from -1 to 1: 1 when `y` rises with `x` on a line, -1 when it falls on one, and
near 0 when they have no such relation. It is NaN when one of the two never changes.

## Distances

```text
fn distance(a: Numbers, b: Numbers, kind: Distance = Distance.Euclidean) -> float64
fn distances(a: Matrix, b: Matrix, kind: Distance = Distance.Euclidean) -> Matrix[float64]
```

`distances` measures each row of `a` to each row of `b`: element `[i, j]` is the distance from
row `i` to row `j`. Its [`argmin(axis=1)`](../../02-intermediate/11-matrices.md) names the nearest row
of `b` for each row of `a`.

| `Distance` | Distance |
|---|---|
| `Euclidean` | the straight line |
| `Manhattan` | the sum of the steps along each axis |
| `Chebyshev` | the longest of these steps |
| `Cosine` | how much the directions differ, from 0 for the same one to 2 for the opposite |
| `Hamming` | the number of places that differ |

The cosine of a point at zero, which has no direction, is NaN.

## Which numbers

- `[1, 2, 3]` works: the integers become `float64`. A `list[int64]` is an error of the compiler,
  because a `float64` does not hold every large one. Where you know that they are small, write
  `let numbers: list[float64] = values`. A `Matrix[int64]` needs `try m.convert[float64]()`.
- No values, two rows of different lengths, one value with `sample=true`, and a `part` outside
  0 to 1 are mistakes in the program, and end it.
- A NaN among the values makes the result NaN.
- The sums keep what each step would round away, so small values are not lost beside large ones:
  `stats.mean([1.0e16, 1.0, -1.0e16])` is a third of 1. `m.mean()` of a matrix adds in the simple way,
  which is faster.

A matrix has [`median` and `quantile`](../../02-intermediate/11-matrices.md#sums-and-other-reductions) as methods too, for one
row or column at a time.

[Standard library](../README.md)

Designed in: [SEP-087: Statistics](../../../proposals/087-statistics.md).
