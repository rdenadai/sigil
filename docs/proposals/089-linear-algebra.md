---
sep: 089
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [numerical-computing]
depends-on: [059]
related: [097, 098]
---

# Linear Algebra

> **Status:** implemented. Answers #373. Extends [SEP-059](059-numeric-matrices.md).

**Guide:** [`std.numbers.linalg`](../lang/std/numbers/linalg.md). **Example:** [`38-linear-algebra.sl`](../examples/02-intermediate/38-linear-algebra.sl).

## Motivation

Matrices can be multiplied, but not divided: nothing finds the `x` in `a x = b`. Fitting a line to
points needs that, and so do physics and graphics.

## Proposal

```sigil
import std.numbers.linalg as linalg

fn main() -> Result[None, Error]:
    let a = m![[2, 1], [1, 3]]
    let b = m![3, 5]
    let x = try linalg.solve(a, b)
    print(x)                                          # [0.8, 1.4]
    print(a.matmul(x))                                # about [3, 5]

    let points = m![[1, 0], [1, 1], [1, 2]]
    print(try linalg.least_squares(points, m![1, 3, 5]))      # about [1, 2]: y = 1 + 2x
    return Ok(None)
```

| Function | Result |
|---|---|
| `solve(a, b)` | the `x` with `a x = b`; `b` has one dimension, or a column for each question |
| `least_squares(a, b)` | the `x` that comes closest, for more rows than columns |
| `inverse(a)` | the matrix that undoes `a`. For `a x = b`, `solve` is faster and more exact |
| `determinant(a)` | a `float64` |
| `rank(a)` | how many rows say something new, an `int64` |
| `norm(a)` | the length of a vector, or the same for a matrix, a `float64` |

- `solve`, `inverse`, and `least_squares` give a `Result`: whether there is one answer depends on
  the numbers. `LinalgError` has a `message`, and there is one cause: **the matrix is singular**,
  or so close to it that no digit of the answer would be right.
- A matrix that is not square, and lengths that do not fit, are mistakes, and end the program, as
  in `matmul`.
- `float32` stays when every matrix of the call has it, everything else becomes a `float64`. A NaN
  gives a NaN.
- The last digits can differ between computers.

## Implementation notes

- C in the runtime: LU with pivots for `solve`, `inverse`, and `determinant`, and Householder QR
  with pivots for the others. Good up to some thousand rows. It is in
  `src/runtime/matrix/linalg.c`, and computes in `float64` also for a `float32`.
- LU takes rows and columns that are divided by powers of two, so a unit does not make a matrix
  look singular. The condition is estimated from the factors (Hager and Higham).
- Tests: known systems, Hilbert matrices, and random ones against exact fractions, and larger ones
  where `a x` is compared with `b`.

## Alternatives considered

- **LAPACK of the system.** Faster for large matrices, and one more thing to install for everyone.
  It can come later behind the same functions.
- **Methods**, `a.solve(b)`. A matrix has many methods already, and few programs need these.

## Decisions

| Question | Decision |
|---|---|
| C of our own, or LAPACK? | our own for the start |
| When is a matrix as good as singular? | when its condition is worse than the distance between two numbers of its type. For `least_squares` and `rank`, what is left of a column counts as noise below that distance, times the longer side, times the longest column |
| Does the unit of a column count for `rank`? | yes, as in NumPy: a tiny row beside a large one can be noise. `solve` does not mind it |
| Fewer rows than columns in `least_squares`? | ends the program: many answers fit |
| `rank` with a NaN or an infinity? | ends the program: an `int64` has no NaN |
| `norm` of a matrix? | the square root of the sum of all squares (Frobenius) |
| One matrix of `float32` and one of `float64`? | the answer is a `float64` |

## Not included

- Eigenvalues, singular values, and the parts of LU and QR as results. They need numbers with an
  imaginary part, or an agreement on signs.

## Revision history

### Update — 2026-12-28

- Recorded matrix prerequisites and linked the accepted product and decomposition
  designs.
