---
sep: 089
status: proposed
proposed: 2026-12-25
approved:
implemented:
superseded-by:
---

# Linear Algebra

> **Status:** proposed. Answers #373. Extends [SEP-059](059-numeric-matrices.md).

## Motivation

Matrices can be multiplied, but not divided: nothing finds the `x` in `a x = b`. Fitting a line to
points needs that, and so do physics and graphics.

## Proposal

```sigil
import std.linalg as linalg

fn main() -> Result[None, Error]:
    let a = m![[2, 1], [1, 3]]
    let b = m![3, 5]
    let x = try linalg.solve(a, b)
    print(x)                                          # [0.8, 1.4]
    print(a.matmul(x))                                # [3, 5]

    let points = m![[1, 0], [1, 1], [1, 2]]
    print(try linalg.least_squares(points, m![1, 3, 5]))      # [1, 2]: y = 1 + 2x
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
- `float32` stays, everything else becomes a `float64`. A NaN gives a NaN.
- The last digits can differ between computers.

## Implementation notes

- C in the runtime: LU with pivots for `solve`, `inverse`, and `determinant`, and Householder QR
  with pivots for the others. Good up to some thousand rows.
- Tests: known systems, Hilbert matrices, random ones where `a x` is compared with `b`, NumPy as
  the other side.

## Alternatives considered

- **LAPACK of the system.** Faster for large matrices, and one more thing to install for everyone.
  It can come later behind the same functions.
- **Methods**, `a.solve(b)`. A matrix has many methods already, and few programs need these.

## Open questions

| Question | Recommendation |
|---|---|
| C of our own, or LAPACK? | our own for the start |

## Not included

- Eigenvalues, singular values, and the parts of LU and QR as results. They need numbers with an
  imaginary part, or an agreement on signs.
