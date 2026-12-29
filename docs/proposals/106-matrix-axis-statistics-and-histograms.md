---
sep: 106
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [numerical-computing]
depends-on: [059, 087]
related: [088, 089]
---

# Statistics, Regression and Histograms

> **Status:** accepted on 2026-12-29. Implementation tracked in [#733](https://git.rdenadai.dev/rdenadai/sigil/issues/733).

## Motivation

[SEP-087](087-statistics.md) provides scalar summaries over numeric lists and
matrices. [SEP-059](059-numeric-matrices.md) already supplies axis reductions
for mean, median, quantile and variance. Joint summaries still need an explicit
axis contract, and callers in statistics, image and audio need one histogram
definition.

## Interfaces

Extend `std.numbers.stats`. Keep the existing scalar functions and matrix
methods. `Numbers` means the public input family of SEP-087. Its matrix
subset covers int8, int32, float32 and float64. Use explicit conversions
where a wider integer might lose precision. In the following signatures
`M` abbreviates `Matrix[float64]`. All scalar summaries return `float64`
except the regression record.

- `weighted_mean(x: Numbers, weights: Numbers)` uses nonnegative weights
  of the same shape with a strictly positive total.
- `percentile(x: Numbers, p: float64)` evaluates the existing quantile at
  `p / 100`, for `0 <= p <= 100`. `iqr(x: Numbers)` is P75 minus P25.
- `skewness(x: Numbers)` and `kurtosis(x: Numbers)` return population
  standardized moments of order three and four. Kurtosis subtracts three
  so a normal population has excess kurtosis zero.
- `spearman(x: Numbers, y: Numbers)` computes Pearson correlation of the
  average ranks, including ties. Existing `correlation(x, y)` stays Pearson.
- `linear_fit(x: Numbers, y: Numbers) -> Line` returns `slope`,
  `intercept` and `r_squared` as float64 fields. Fit y from x with a
  free intercept by ordinary least squares.
- `correlation_matrix(x: M, method: Method = Method.Pearson) -> M` and
  `covariance_matrix(x: M, sample: bool = false) -> M` take rank-two
  observations in rows and variables in columns. The result has one row
  and column per variable. `Method` supports Pearson and Spearman.

### Per-axis operations

Each of `weighted_mean`, `percentile`, `iqr`, `skewness`, `kurtosis`,
`spearman` and `correlation` has a corresponding `_axis` function taking
M inputs and a final `axis: int64` after any required parameters. For
example, `percentile_axis(x: M, p: float64, axis: int64) -> M`.
`covariance_axis(x: M, y: M, axis: int64, sample: bool = false) -> M`
keeps the optional sample switch last. `linear_fit_axis(x: M, y: M,
axis: int64) -> Lines` has the same three fields as Line, each an M.

All axis outputs preserve rank with the selected extent replaced by one.
Apply SEP-059 axis checks. Paired inputs must have equal shapes, including
weights. Each slice is independent. For shape [3, 2], axis 0 produces
[1, 2]. A matrix of correlations over the same data produces [2, 2].

### Histograms

- `histogram(values: Numbers, edges: list[float64]) -> Result[Histogram, HistogramError]`
  uses explicit boundaries. Histogram contains copied `edges` and
  `counts: list[int64]`.
- `auto_histogram(values: Numbers, method: Bins = Bins.Auto) -> Result[Histogram, HistogramError]`
  chooses equal-width bins over the observed range. One optional argument
  selects a strategy or a fixed count. The result includes the actual edges
  so a later sample can reuse them with `histogram`.
- `histogram_axis(x: M, edges: list[float64], axis: int64) -> Result[Matrix[int64], HistogramError]`
  replaces that axis with the bin count. Explicit shared edges make
  neighboring slices comparable.
- `histogram_nd(points: M, edges: list[list[float64]]) -> Result[Matrix[int64], HistogramError]`
  takes one point per row, one edge list per column. Result dimension i
  has length `edges[i].len() - 1`. Require at least one column.

### Choosing a bin count

For n finite observations spanning a positive range R, use the following
variants of `Bins`. Compute quartiles by the same linear interpolation as
`stats.quantile` in SEP-087.

| Method | Number of bins |
| --- | --- |
| `Auto` | Larger of the Sturges and Freedman–Diaconis counts |
| `Sqrt` | ceil(√n) |
| `Sturges` | 1 + ceil(log₂ n) |
| `FreedmanDiaconis` | ceil(R × ∛n / (2 × IQR)), at least one |
| `Count { value: int64 }` | Exactly the given positive count |

For fewer than four observations or zero IQR, use Sturges in place of
Freedman–Diaconis, including in Auto. For a constant c, even a singleton,
use [c − 0.5, c + 0.5] and one bin unless an explicit Count is supplied.
A nonpositive Count gives `InvalidBins`. Compute the range and quartile
differences with common scaling to avoid intermediate overflow. Return
`Overflow` before allocation if the requested or estimated count, the
extra edge or either storage size cannot be represented. Pin both outer
edges to the chosen endpoints and reject collapsed or nonfinite edges.

## Complete example

```sigil
import std.numbers.stats as stats
from std.numbers.stats import Bins

fn main() -> Result[None, Error]:
    try summarize()
    return Ok(None)

fn summarize() -> Result[None, stats.HistogramError]:
    let x = [1.0, 2.0, 3.0]
    let y = [3.0, 5.0, 7.0]
    let line = stats.linear_fit(x, y)
    print(line.slope)                    # 2
    print(stats.spearman(x, y))          # 1
    let rows = m![[1.0, 3.0], [2.0, 5.0], [3.0, 7.0]]
    print(stats.percentile_axis(rows, 50.0, axis=0))  # [[2, 5]]
    let bins = try stats.histogram(x, [1.0, 2.0, 3.0])
    print(bins.counts)                   # [1, 2]
    let automatic = try stats.auto_histogram(x)
    print(automatic.counts)              # [1, 1, 1]
    let simple = try stats.auto_histogram(x, method=Bins.Sqrt)
    print(simple.counts)                 # [1, 2]
    let fixed = try stats.auto_histogram(x, method=Bins.Count { value: 1 })
    print(fixed.counts)                  # [3]
    return Ok(None)
```

## Semantics and errors

Follow SEP-087 for empty reductions, incompatible lengths, invalid sample
sizes and invalid parameters. Invalid weights, including nonfinite weights,
and percentile bounds are precondition failures. Nonfinite observations in
the new moment, fit and rank operations give NaN for the affected slice.
A constant slice has undefined correlation, skewness and kurtosis. A fit
requires at least two points. With constant x all fields are NaN. With
varying x and constant y the slope is zero and R squared is NaN. Otherwise
R squared is the square of the Pearson correlation.

Histograms use typed errors for externally supplied data. Check shape and
configuration first. For explicit edges check them from left to right,
then observations in logical row-major order. For generated edges validate
the observations in that order before estimating the count. Require at least
two finite strictly increasing edges.
Use half-open bins except for a closed rightmost boundary. Empty input
with explicit edges yields zero counts. Automatic range selection requires
finite, nonempty input. Report `InvalidShape`, `InvalidBins`, `InvalidEdges`,
`EmptyInput`, `NonfiniteValue`, `OutsideRange` or `Overflow` as appropriate,
with the first offending logical position when available. Return
`InvalidEdges` when rounding would collapse adjacent generated boundaries.
Check shape and byte products before allocation and additions before
incrementing bins. Discard partial counts on error.

## Implementation notes and performance

Implement in Sigil using SEP-087 scaling and compensated sums. Center
observations before computing products. Rescale weights by the maximum
before accumulation. Rank by sorting original positions once per variable.
Moment summaries and linear fitting need linear work and constant scratch
per slice. Ranking and sorted percentiles need O(n log n) work and O(n)
scratch. Reuse scratch between slices. Pairwise Pearson over d columns
takes O(n × d²) work plus the square output. Locate bins with binary
search. Auto and Freedman–Diaconis share one sorted copy for both
quartiles when needed. Sqrt, Sturges and Count require only a linear scan
and constant scratch for selecting the range and count, plus output.
Dense multidimensional counts require the product of all bin counts.

## Decisions and alternatives considered

Explicit axis functions keep return types predictable. Separate automatic
bin selection keeps a fixed-edge empty histogram useful. Auto adapts to the data
spread while Sqrt remains a cheap alternative. A single enum prevents
conflicting count and method arguments. Adaptive density estimators, hypothesis
tests, sparse histograms and multivariate regression remain separate work.

## Validation

Check ties, translated and rescaled data, constant slices, invalid weights,
empty axes, singleton samples, every bin edge, adjacent floating values,
allocation overflow and counted overflow via a test hook. Compare slices
against scalar calls and verify counts sum to the number of observations.
Verify the small-sample fallback, tied quartiles with nonconstant data,
outliers, fixed counts over a constant range and estimated count overflow.
Use independent high-precision fixtures for large offsets. Benchmark tall
and wide inputs, sorted and shuffled ranks, strided axes and increasing
bin products in `tests/benchmarks/`. Record throughput and peak memory in
both build modes, including scratch reuse against separate slice calls.

## Revision history

### Update — 2026-12-28

- Added axis statistics, correlation matrices, linear regression and multidimensional
  histograms.
- Consolidated automatic and explicit bin counts under `Bins`, including fallback
  rules for small samples and tied quartiles.
- Indexed the proposal under `numerical-computing` and recorded prerequisites for
  implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Accepted the statistics and histogram APIs. Existing calculations are unchanged.
