---
sep: 102
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Scalar Math and Checked Integer Helpers

> **Status:** proposed. Answers [#731](https://git.rdenadai.dev/rdenadai/sigil/issues/731).

## Motivation

`std.numbers.math` already provides scalar `hypot`, `atan2`, rounding, and other
operations via [compiler declarations](../../src/analyzer/standard/numbers.py).
[SEP-059](059-numeric-matrices.md) includes elementwise `log1p` and `expm1`.
Scalar callers need their accurate near-zero forms, and applications lack a small
set of checked exact-integer functions.

## Proposed interfaces

| Candidate interface | Behavior |
| --- | --- |
| `math.log1p(x: float64) -> float64` | Compute the natural logarithm of one plus `x`, preserving accuracy near zero. |
| `math.expm1(x: float64) -> float64` | Compute the exponential of `x` minus one, preserving accuracy near zero. |
| `math.gcd(a: int64, b: int64) -> Result[int64, IntegerMathError]` | Return the nonnegative greatest common divisor. |
| `math.lcm(a: int64, b: int64) -> Result[int64, IntegerMathError]` | Return the nonnegative least common multiple. |
| `math.factorial(n: int64) -> Result[int64, IntegerMathError]` | Return the exact product for nonnegative `n`. |

```sigil
import std.numbers.math as math

fn main():
    print(math.log1p(1e-16))
    print(math.gcd(-54, 24))  # Ok(6)
    print(math.lcm(12, 18))   # Ok(36)
    print(math.factorial(21)) # Err(overflow)
```

## Semantics

For the float functions, keep the existing scalar treatment of NaN and
infinity. Preserve signed zero. `log1p(-1.0)` is negative infinity and
`log1p(x)` for `x < -1.0` is NaN. `expm1(-infinity)` is `-1.0`. Retain the
same accuracy contract in default and optimized programs, with tolerances
that allow platform variation.

`gcd(0, 0)` and `lcm(a, 0)` are zero. Magnitude arithmetic must handle
`INT64_MIN` without signed overflow. For example, `gcd(INT64_MIN, 2)` is
representable and `gcd(INT64_MIN, 0)` is not. Divide by the gcd before
multiplying in `lcm` and check the exact result. `factorial(0)` is one.
A negative factorial input returns `OutsideDomain`. An exact result beyond
`int64` returns `Overflow`. These cases are ordinary typed errors with a
stable reason and operation name.

## Scope and validation

Keep vector operations on iterators and matrices on their established API.
Defer a general `sign` function until signed zero and NaN semantics have an
agreed caller use case. Review a named kernel's accuracy and error semantics
before routing callers between scalar and matrix code.

Validate near-zero accuracy, subnormals, special values and signed zeros in
both compilation modes. Check exact range boundaries, including
`factorial(20)` and `factorial(21)`, mixed signs and integer minima. Verify
functional parity in the reference and native compilers.
