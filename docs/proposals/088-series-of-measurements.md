---
sep: 088
status: proposed
proposed: 2026-12-25
approved:
implemented:
superseded-by:
---

# Series of Measurements

> **Status:** proposed. Answers #374, #375, and #376.

## Motivation

A sensor gives a value now and then. Programs ask for the value between two of them, for the sum
over time, or for a smoother line. Each is a few lines, and each has an edge that goes wrong.

## Proposal

```sigil
import std.series as series

fn main() -> None:
    let hours = [0.0, 10.0, 20.0]
    let power = [0.0, 100.0, 50.0]
    print(series.interpolate(hours, power, 2.5))                # 25
    print(series.integrate(power, hours))                       # 1250
    print(series.moving_average([1.0, 2.0, 3.0, 6.0], 2))       # [1.5, 2.5, 4.5]
    print(series.convolve([1.0, 2.0, 3.0], [1.0, 1.0]))         # [1, 3, 5, 3]
```

| Function | Result |
|---|---|
| `interpolate(x, y, at, outside='error')` | the value on the line between two points. `at` is a number, or many |
| `integrate(y, x)`, `integrate(y, step=1.0)` | the area below the lines |
| `differences(values)` | each value less the one before |
| `moving_average(values, window)` | the average of each full window: `len - window + 1` values |
| `convolve(values, kernel, mode='full')` | each value spread by the kernel |
| `correlate(values, pattern, mode='full')` | how well the pattern fits at each place |

- `outside` says what happens beside the first and the last point: `'error'` ends the program,
  `'nearest'` takes the value at the end. A line that goes on by itself is a guess, so it is not
  here.
- `mode` is `'full'`, `'same'` for as many values as came in, or `'valid'` for places where the
  whole kernel fits.
- The first result of `correlate` with `'full'` is for the pattern `len(pattern) - 1` places
  before the start, and each next one a place later.
- `x` has to grow. Two lengths that differ, a window larger than the values, and points that do
  not grow end the program.
- A list gives a list, and a matrix with one dimension a matrix. For the rows of a matrix, use a
  loop.
- Integers become a `float64`, as in `std.stats` (#372). A NaN stays one in each result that uses
  it.

## Implementation notes

- In Sigil. Values from NumPy and SciPy are the other side.

## Alternatives considered

- **Three modules**, `interpolate`, `integrate`, and `signal`, as in SciPy. Two or three functions
  in each.
- **An object that is made once for many questions.** `at` takes many at once, and that is as
  fast.

## Open questions

| Question | Recommendation |
|---|---|
| `outside`: an error, or the nearest value, when nothing is said? | an error: the other one hides wrong data |

## Not included

- Curves instead of lines, filters, and the Fourier transform.
