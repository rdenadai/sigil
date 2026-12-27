---
sep: 106
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Matrix Axis Statistics and Histograms

> **Status:** proposed. Answers [#733](https://git.rdenadai.dev/rdenadai/sigil/issues/733).

## Motivation

[SEP-087](087-statistics.md) provides scalar summaries over numeric lists and
matrices. [SEP-059](059-numeric-matrices.md) already supplies axis reductions
for mean, median, quantile and variance. Joint summaries still need an explicit
axis contract, and callers in statistics, image and audio need one histogram
definition.

## Proposed interfaces

- `stats.correlation_axis(a: Matrix[float64], b: Matrix[float64], axis: int64) -> Matrix[float64]`
  applies the existing Pearson correlation slice by slice.
- `stats.covariance_axis(a: Matrix[float64], b: Matrix[float64], axis: int64, sample: bool = false) -> Matrix[float64]`
  does the same for covariance, preserving the existing sample option.
- `stats.histogram(values: Numbers, edges: list[float64]) -> Result[Histogram, HistogramError]`
  counts finite observations in explicit bins. `Numbers` denotes the existing
  numeric input family of SEP-087. The result contains `counts: list[int64]`
  and a copy of `edges`.

```sigil
import std.numbers.stats as stats

fn main():
    let values = m![[1.0, 10.0], [2.0, 20.0], [3.0, 40.0]]
    print(values.mean(axis=0))
    print(stats.correlation_axis(values, values, axis=0))
    print(stats.histogram([0.0, 0.5, 1.0], [0.0, 0.5, 1.0]))
```

## Semantics

An explicit axis retains rank and replaces the reduced extent with one,
including for a rank-one input. Require the two input shapes to match and use
the axis validation of SEP-059. A constant or otherwise degenerate slice follows
the corresponding scalar statistic, even when neighboring slices have valid
results. Keep the existing scalar functions and existing one-matrix methods.

Histogram edges must be finite, strictly increasing, with at least two
elements. Count `[left, right)` in every bin except the last, which includes
the rightmost edge. Values outside the edges produce `OutsideRange`; nonfinite
observations produce `NonfiniteValue`. Empty input returns zero counts.
Report checked count overflow. Define one deterministic order for validation:
edges first, then input in traversal order. Accept explicit edges initially so
constant and empty input need no inferred interval policy.

## Validation

Compare joint reductions to calls on the individual slices of rank-two and
rank-N fixtures. Cover invalid axes, shape mismatches, empty and constant
slices, and insufficient sample size. For histograms, test every edge, adjacent
floating-point values, repeated inputs, nonfinite values and count overflow
through a controlled test hook. Coordinate shared sorting and measurement with
#691. Defer inferred bin edges, histogram axes, Spearman and regression until
these result shapes and edge rules settle.
