---
sep: 087
status: proposed
proposed: 2026-12-25
approved:
implemented:
superseded-by:
---

# Statistics

> **Status:** proposed. Answers #372 and #371.

## Motivation

A matrix has `mean`, `var`, and `std` ([SEP-059](059-numeric-matrices.md)). For a list of numbers
there is nothing, and nothing gives a median or says how far two rows of numbers are apart.

## Proposal

```sigil
import std.stats as stats

fn main() -> None:
    let times = [12.0, 15.0, 11.0, 90.0]
    print(stats.mean(times))                        # 32
    print(stats.median(times))                      # 13.5
    print(stats.quantile(times, 0.95))              # 78.75
    print(stats.describe(times))

    print(stats.distance([1.0, 2.0], [4.0, 6.0]))                       # 5
    print(stats.distance([1.0, 2.0], [4.0, 6.0], kind='manhattan'))     # 7
```

| Function | Result |
|---|---|
| `mean(values)`, `median(values)` | `float64` |
| `quantile(values, part)` | the value below which this part lies, from 0 to 1; between two values, a line |
| `variance(values, sample=false)`, `deviation(values, sample=false)` | with `sample=true`, for values that stand for many more |
| `covariance(x, y, sample=false)`, `correlation(x, y)` | how two rows of values move together |
| `describe(values)` | a record: `count`, `mean`, `deviation`, `min`, `q1`, `median`, `q3`, `max` |
| `distance(a, b, kind='euclidean')` | how far two points are apart |
| `distances(a, b, kind='euclidean')` | a matrix: each row of `a` to each row of `b` |

`kind` is `'euclidean'`, `'manhattan'`, `'chebyshev'`, `'cosine'`, or `'hamming'`, the number of
places that differ. Another word is an error when the program is compiled.

The values are a `list` or a matrix. A matrix also has `median(axis)` and `quantile(part, axis)`
as methods, next to those that exist.

### Rules

- **Nothing to count is a mistake**, as in a matrix: `mean([])` ends the program. So do lists of
  two lengths, a `part` outside 0 to 1, and one value with `sample=true`.
- Integers become a `float64`. A list of `int64` is an error of the compiler, because large ones
  would lose digits: convert it where you know that it is fine.
- A NaN among the values makes the result NaN.
- The correlation with a row that never changes, and the cosine of a point at zero, are NaN: there
  is no answer.
- Sums are made so that small values do not get lost beside large ones.

## Implementation notes

- In Sigil, on the operations of matrices. Python's `statistics` and values from SciPy are the
  other side.

## Alternatives considered

- **A module for distances**, and a function for each. Eleven names for two questions.
- **`Result` for an empty list.** Each `stats.mean` would need a `try`, and a matrix already
  decided this.

## Open questions

| Question | Recommendation |
|---|---|
| `variance` for all values, or for a sample, when nothing is said? | all values, as `var()` of a matrix |

## Not included

- Tests of hypotheses and distributions, and distances between texts.
