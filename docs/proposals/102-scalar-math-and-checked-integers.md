---
sep: 102
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [numerical-computing]
depends-on: [018, 059]
related: [087, 089]
---

# Scalar and Matrix Math

> **Status:** accepted on 2026-12-29. Implementation tracked in [#731](https://git.rdenadai.dev/rdenadai/sigil/issues/731).

## Motivation

`std.numbers.math` already provides scalar `hypot`, `atan2`, rounding, and other
operations via [compiler declarations](../../src/analyzer/standard/numbers.py).
[SEP-059](059-numeric-matrices.md) includes elementwise `log1p` and `expm1`.
Scalar callers need their accurate near-zero forms, and applications lack a small
set of checked exact-integer functions.

## Interfaces

Every operation below has both a scalar and an elementwise form. Import
`std.numbers.math` for numbers and `std.numbers.matrix` for array
operations. Keep the existing [matrix conventions](059-numeric-matrices.md).
Write `math.erf(x)` for a scalar, `xs.erf()` for a unary matrix operation
and `matrix.hypot(xs, ys)` for two arrays. No implicit reduction occurs.

### Real functions

Each scalar argument and numeric return is `float64`. A unary method on
`Matrix[F]` returns `Matrix[F]` for `F` equal to `float32` or `float64`.
Binary functions broadcast under SEP-059, including scalar operands.
Predicates return `bool` or a `Matrix[bool]` mask. Tolerances are scalar.

| Scalar | Array counterpart | Meaning |
| --- | --- | --- |
| `math.log1p(x)`, `math.expm1(x)` | `xs.log1p()`, `xs.expm1()` | Natural log of one plus x and exponential minus one, accurate near zero |
| `math.cbrt(x)` | `xs.cbrt()` | Real cube root, including negative inputs |
| `math.hypot(x, y)` | `matrix.hypot(xs, ys)` | Euclidean length with scaled intermediates |
| `math.erf(x)`, `math.erfc(x)` | `xs.erf()`, `xs.erfc()` | Error function and its complement, evaluated directly in the tails |
| `math.gamma(x)`, `math.lgamma(x)` | `xs.gamma()`, `xs.lgamma()` | Gamma and natural log of its absolute value |
| `math.nextafter(x, y)` | `matrix.nextafter(xs, ys)` | Next representable value toward y |
| `math.ulp(x)` | `xs.ulp()` | Spacing at the magnitude of x |
| `math.copysign(x, y)` | `matrix.copysign(xs, ys)` | Magnitude of x with the sign bit of y |
| `math.sign(x)` | `xs.sign()` | Signed unit for nonzero values, signed zero for zero |
| `math.isclose(a, b, rtol=1e-5, atol=1e-8)` | `matrix.isclose(a, b, rtol=1e-5, atol=1e-8)` | Symmetric comparison from SEP-059 |

Scalar `cbrt` and `hypot` and matrix `log1p`, `expm1` and `isclose`
already exist. Keep those implementations subject to the same tests.
Complete the corresponding surface for existing scalar operations too.
`xs.radians()` and `xs.degrees()` convert angle units and `xs.clip(low, high)`
is the array spelling of `math.clamp(x, low, high)`. Retain the existing
root, power, rounding, exponential, logarithmic, trigonometric, `atan2`,
`is_nan` and `is_finite` interfaces. Constants remain scalars.

### Checked integer functions

All scalar parameters are `int64`. Each function returns
`Result[int64, IntegerMathError]`. For matrix inputs accept integer
dtypes only, widen losslessly to `int64` and return a single
`Result[Matrix[int64], IntegerMathError]`. This includes rank zero.
The error type belongs to `std.numbers.math` and is shared by both modules.

| Scalar | Array counterpart | Exact result |
| --- | --- | --- |
| `math.gcd(a, b)` | `matrix.gcd(a, b)` | Nonnegative greatest common divisor, including zero for two zeros |
| `math.lcm(a, b)` | `matrix.lcm(a, b)` | Nonnegative least common multiple, zero if either input is zero |
| `math.factorial(n)` | `ns.factorial()` | Product from 1 to n, including 1 for zero |
| `math.comb(n, k)` | `matrix.comb(ns, ks)` | Ways to choose k distinct items without ordering |
| `math.perm(n, k)` | `matrix.perm(ns, ks)` | Ordered selections without replacement |
| `math.isqrt(n)` | `ns.isqrt()` | Largest integer whose square is at most n |

## Complete examples

```sigil
import std.numbers.math as math
import std.numbers.matrix as matrix

fn main() -> Result[None, Error]:
    try compute()
    return Ok(None)

fn compute() -> Result[None, math.IntegerMathError]:
    let n: Matrix[int32] = m![[3, 4], [5, 6]]
    print(try math.comb(5, 2))
    print(try matrix.comb(n, 2))
    print(try n.factorial())
    print(matrix.hypot(m![[3.0], [0.0]], m![[4.0, 0.0]]))
    print(math.isclose(math.expm1(math.log1p(0.25)), 0.25))
    return Ok(None)
```

Expect 10, then `[[3, 6], [10, 15]]` and `[[6, 24], [120, 720]]`.
The two length vectors broadcast to `[[5, 3], [4, 0]]`. The comparison is true.

## Semantics

Use the same IEEE special-value behavior in both build modes.
`log1p(-1)` gives negative infinity and smaller inputs give NaN.
`expm1(-infinity)` is -1. Preserve negative zero in both functions, cube
root, sign and erf. Sign of NaN is NaN. For gamma, negative integers
produce NaN and signed zero gives the corresponding signed infinity.
Log-gamma gives positive infinity at poles. At negative infinity gamma
gives NaN and log-gamma gives positive infinity. An infinite magnitude
dominates NaN in hypot. `isclose` follows the existing symmetric tolerance
rule, including its rejection of NaN and negative tolerances.

Float32 normally computes through float64 with one final rounding.
Spacing and bit operations (`nextafter`, `ulp` and `copysign`) operate
directly in the result format. Equal operands in `nextafter` return the
target, including its zero sign. At zero use the least positive subnormal
for ulp, at the largest finite magnitude use the distance to its predecessor.
Infinity has infinite ulp. NaN propagates in spacing operations. Do not
implicitly convert an integer array to a real array.

## Error handling

`IntegerMathError` carries `operation: string`, `reason: IntegerMathReason`,
a `message: string` and `index: Option[list[int64]]`. Scalars omit the index. Return
`OutsideDomain` for negative n or k in factorial, selections and integer
square root as applicable. For nonnegative k greater than n the selection
count is zero. An exact result above the signed maximum gives `Overflow`.
Signed inputs to gcd and lcm are valid, including the minimum integer.
`gcd(INT64_MIN, 2)` gives 2 while `gcd(INT64_MIN, 0)` overflows.

Validate broadcast shapes before evaluating entries, using the usual
SEP-059 shape trap. Report the first failing logical row-major coordinate
and discard partial output. For `[[5, 21], [-1, 0]]` factorial reports
`Overflow` at `[0, 1]`. Empty axes preserve the broadcast shape and
evaluate no elements.

## Implementation notes and performance

Write exact arithmetic and matrix traversal in Sigil. Use Euclid on safe
magnitudes, divide before multiplying for lcm, cancel common factors before
each product in combinations and use integer comparisons for square root.
Reject factorial above 20 immediately. Keep selection loops proportional to
`min(k, n-k)` for combinations and k for permutations, terminating on proven
overflow. Avoid intermediate signed overflow even when the answer fits.

Reuse the existing math lowering and platform math routines where needed
for accuracy. Require a thread-safe log-gamma implementation without shared
sign state. An extra native backend would require separate justification
under [SEP-094](094-native-dependencies.md). Traverse strided views directly.
Target one output allocation and scratch proportional to rank, with work
linear in output elements times the scalar cost.

## Alternatives considered and decisions

Arrays of individual results cannot be represented by the matrix dtype
contract. One checked result keeps the output numeric and gives a precise
failure location. Keep accurate near-zero functions separate from naïve
compositions. Defer arbitrary precision, complex extensions and reductions.

## Validation

Generate scalar and array cases from the same table. Check tiny magnitudes,
signed zeros, poles, infinities and subnormals, including adjacent float32
values. Compare finite results to high-precision fixtures with documented
per-function error bounds. Test exact integer results against arbitrary
precision fixtures, including 20! and 21!, k equal to zero and n, and
noncontiguous failing inputs. Under `tests/benchmarks/` measure time per
element, allocations and peak RSS against explicit scalar loops in both
build modes for contiguous, broadcast and transposed operands. Include
early and late failure to check disposal of partial arrays.

## Revision history

### Update — 2026-12-28

- Paired every proposed scalar operation with a matrix form. Specified broadcasting,
  precision and the first failing coordinate for checked integer operations.
- Indexed the proposal under `numerical-computing` and recorded prerequisites for
  implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Accepted the scalar and matrix APIs. Checked operations await implementation.
