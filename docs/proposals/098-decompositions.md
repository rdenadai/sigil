---
sep: 098
status: accepted
proposed: 2026-12-26
approved: 2026-12-26
implemented:
superseded-by:
categories: [numerical-computing]
depends-on: [089, 097]
related: [095]
---

# Decompositions

> **Status:** accepted. Answers [#667](https://git.rdenadai.dev/rdenadai/sigil/issues/667). Extends
> [SEP-089](089-linear-algebra.md). Needs the kernels of SEP-097
> ([#666](https://git.rdenadai.dev/rdenadai/sigil/issues/666)).

## Motivation

`std.numbers.linalg` solves equations, but does not show the parts of a matrix. In which direction do
points differ most? Which columns say the same thing twice? How do two values move together? Each
answer comes from one of four well-known ways to split a matrix. SEP-089 left them out, because their
signs needed a rule.

This proposal also ports all six existing linear algebra functions from the C runtime to Sigil.
The complete module uses the same library and kernel structure for the existing operations and the new decompositions.

## Proposal

```sigil
import std.numbers.linalg as linalg

fn main() -> Result[None, Error]:
    print(try linalg.cholesky(m![[4, 0], [0, 9]]))        # [[2, 0], [0, 3]]
    let parts = linalg.svd(m![[3, 0], [0, -2]])
    print(parts.values)                                   # [3, 2]
    return Ok(None)
```

| Function | Result | Together they give `a` |
|---|---|---|
| `cholesky(a)` | `Result[Matrix, LinalgError]`: a matrix `l` with zeros above the diagonal | `l.matmul(l.transpose())` |
| `qr(a)` | `QR { q, r }`: directions at right angles, and a matrix with zeros below the diagonal | `q.matmul(r)` |
| `svd(a)` | `SVD { left, values, right }`: how much `a` stretches, and in which directions | `(left * values).matmul(right.transpose())` |
| `eigh(a)` | `Eigen { values, vectors }`: the directions that a symmetric `a` only stretches | `(vectors * values).matmul(vectors.transpose())` |

### The parts

For a matrix with `m` rows and `n` columns, and `k` the smaller of the two:

| Part | Shape |
|---|---|
| `cholesky` | `[n, n]` |
| `q`, `r` | `[m, k]`, `[k, n]` |
| `left`, `values`, `right` | `[m, k]`, `[k]`, `[n, k]` |
| `values`, `vectors` of `eigh` | `[n]`, `[n, n]` |

- A direction is always a **column**, also in `right`. NumPy gives the rows of `right` instead.
- `values` go from the largest to the smallest, in both functions. The strongest direction is the first
  one. NumPy sorts `eigh` the other way around.
- **Signs.** A direction and its opposite are both right, so there is a rule. In each column of `right`
  and of `vectors` the number farthest from zero is positive, and the first one of them when several are
  equally far. `left` follows `right`. The diagonal of `r` is never negative, and that of `cholesky` is
  positive. When two values are the same, their directions are not unique, and rounding decides.

### When there is no answer

| Case | What happens |
|---|---|
| `cholesky` of a matrix that is not positive definite, or so close that no digit would be right | `Err(LinalgError)`: it depends on the numbers, like `solve` |
| failure to converge in `svd` or `eigh` | ends the program with a diagnostic naming the operation |
| not square, for `cholesky` and `eigh` | ends the program, as in `solve` |
| not symmetric, for `cholesky` and `eigh` | ends the program. Differences that `matrix.isclose` accepts are rounding, and the average of both numbers is used |
| not two dimensions | ends the program |
| a NaN or an infinity | every number of every part is NaN, as in `solve`. No error |
| a side of length 0 | parts with a side of length 0 |

The checks run in this order, as in `solve`:

1. The shape: two dimensions, and square for `cholesky` and `eigh`. A wrong shape ends the program,
   whatever the numbers are.
2. A NaN or an infinity: all parts are NaN, symmetric or not, and `cholesky` returns them in `Ok`.
3. For finite numbers, the symmetry, and then whether `cholesky` can go on.

A matrix is positive definite when `x a x` is above zero for every direction `x`. Sums of products such as
`m.transpose().matmul(m)` are, unless one column is a sum of others. The message is
`linalg.cholesky: the matrix is not positive definite`.

"So close" is the rule of SEP-089. The unit of a row and its column does not matter: they are divided by
the root of their diagonal first. What is then left on the diagonal counts as zero below the distance
between two numbers of the type, times the number of rows. `qr` does not decide whether a column counts:
ask `rank`, or look at the small `values` of `svd`.

### Which numbers

The input is a matrix of `float64`, `float32`, `int32`, or `int8`, as in the rest of the module. `cholesky`
keeps `float32`. The fields of the three records are always `Matrix[float64]`: the work is done in
`float64` anyway, and a record has one type for each field. For a smaller one, `convert`. `complex` comes
[later](#complex-numbers). The last digits can differ between computers.

## Written in Sigil

The four new decompositions were prototyped in Sigil. The prototypes were compared with LAPACK through OpenBLAS 0.3.29 on
one thread, using square matrices on an Intel i7-8750H with other work running. The SVD column measures the
one-sided Jacobi prototype and serves as a baseline for the faster method specified below.

| Rows | `cholesky` | `qr` | `eigh` | `svd` |
|---|---|---|---|---|
| 10 | 1 / 1 µs | 2 / 5 µs | 5 / 12 µs | 15 / 20 µs |
| 100 | 0.07 / 0.03 ms | 0.4 / 0.3 ms | 1.3 / 0.9 ms | 7 / 1.7 ms |
| 300 | 3 / 0.6 ms | 14 / 4 ms | 34 / 11 ms | 0.22 / 0.02 s |
| 1000 | 0.07 / 0.01 s | 0.65 / 0.11 s | 1.7 / 0.23 s | 11 / 0.6 s |

Each cell is Sigil / LAPACK.

The prototypes reconstructed the inputs with orthogonal directions. The SVD values in these tests agreed with
LAPACK to 12 or more digits. A normal build was 2 to 7 times slower than the optimized build, so the loops use
the optimized kernels from SEP-097. The initial SVD release requires a reproducible speedup over the Jacobi
prototype on the `1000 × 1000` workload.

### Faster SVD for the initial implementation

1. Scale finite nonzero input into a safe working range. Reduce the matrix to bidiagonal form with Householder
   reflections, using the optimized kernels from SEP-097 for updates. For tall matrices a thin QR reduction
   can first give a smaller problem. For wide matrices solve the transposed problem and exchange the left and
   right factors.
2. Solve the bidiagonal SVD by divide and conquer. Split at negligible off-diagonal entries, solve the subproblems,
   and combine their singular values and vectors. Apply the stored transformations to recover the reduced factors
   of the original matrix. Restore the scale of the singular values and apply the existing ordering and sign rules.
   Report a convergence failure before returning factors. [LAPACK algorithm reference](https://www.netlib.org/lapack/lug/node97.html)
3. Compare the full `svd(a)` call with the Jacobi prototype using the same matrices, precision, compiler options,
   and thread count. Record median elapsed time and peak memory, including reduction, workspace, and recovery of
   both sets of vectors. Include `100 × 100`, `300 × 300`, `1000 × 1000`, and tall and wide cases. Use LAPACK as an
   independent comparison for the final result and keep the Jacobi measurement as the speed baseline.

Validate the scale-normalized reconstruction error and orthogonality of both factors. Compare values on
rank-deficient matrices, clustered singular values, and matrices with known tiny singular values. Report both
absolute error at the scale of the matrix and relative error for nonzero singular values. Bidiagonal reduction
can limit the relative accuracy of tiny values even when reconstruction is accurate. For repeated singular values,
compare the reconstructed matrix and the corresponding subspace. Report the additional workspace alongside the
speedup. [SVD error bounds](https://www.netlib.org/lapack/lug/node97.html)

### How it is built

| Layer | Where |
|---|---|
| the functions, their checks, records, and errors | `src/std/numbers/linalg.sl`, ordinary Sigil |
| the loops | `src/std/numbers/kernels/`, with `ptr[float64]` in `unsafe:` |
| the address of the elements of a matrix | one new internal function of the standard library. A program cannot call it |

Integers and `float32` are converted to `float64` first, as today, so one version of each kernel is enough.

### Complex numbers

[SEP-095](095-complex-numbers-as-elements.md) owns the complex variants of these functions and of those of SEP-089, with their
[result types and Hermitian checks](095-complex-numbers-as-elements.md#linear-algebra). They need the real
kernels of this proposal, and land with them or after them. Until then a complex matrix is a compile-time error.
This proposal delivers the real numbers only, with its comparisons against the C functions.

### Port the existing functions to Sigil

Port `solve`, `inverse`, `determinant`, `rank`, `least_squares`, and `norm` from `src/runtime/matrix/linalg.c` as
part of SEP-098. Keep the public API and numerical contract of [SEP-089](089-linear-algebra.md). Put the API and
its checks in `std.numbers.linalg` and the numerical loops in the Sigil kernels described above. Port the helpers
specific to these routines, including conversion of a computed result back to `float32`.

| Functions | Algorithm and numerical behavior to carry over |
|---|---|
| `solve`, `inverse` | Share pivoted LU, power-of-two row and column scaling, and the reciprocal condition estimate. Preserve the singularity threshold and `LinalgError` messages for each operation. Support all existing right-hand-side shapes for `solve`. |
| `determinant` | Reuse the LU factors, the sign from the row permutations, and the exponent bookkeeping that keeps the product of pivots in range. Preserve zero for an exactly singular factorization and NaN for nonfinite input. |
| `least_squares`, `rank` | Share column-pivoted Householder QR. Preserve each operation's scaling and rank threshold. Least squares can scale columns individually and restore the units of the result. Rank uses a common scale so the relative magnitudes of columns still count. |
| `norm` | Compute the Frobenius norm with a scaled sum of squares for inputs near the floating-point limits. Preserve the results for empty input, NaN, and infinity. |

Carry over the shape checks, vector and matrix result shapes, `float32` and `float64` result selection, and
nonfinite and empty cases. Validate each port against the existing C implementation before switching its calls.
The existing CLI and native tests must pass. Include scale extremes, cases on both sides of the numerical rank
and singularity thresholds, and systems with several right-hand sides. Compare numerical results within the
tolerances of SEP-089 and require agreement on rank and on success or error. Benchmark each full public call on
representative shapes and types with matched settings to verify performance parity.

The ports may land separately under this SEP. The milestone is complete when all six functions and the four new
decompositions run through the Sigil implementation. Remove the superseded C entry points and runtime wiring
after their callers have switched and the tests and benchmarks pass.

## Complete example

```sigil
import std.numbers.linalg as linalg
import std.numbers.matrix as matrix

fn main() -> Result[None, Error]:
    # The length and the width of four leaves. In which direction do they differ?
    let leaves = m![[2, 1], [4, 2], [6, 3], [8, 4]]
    let centered = leaves - leaves.mean(0)
    let parts = linalg.svd(centered)
    print(parts.values)                                   # about [5, 0]: one direction is enough
    print(parts.right)                                    # about [[0.89, -0.45], [0.45, 0.89]]

    # Keep only the strong direction, and build the table again.
    let strong = matrix.where(matrix.greater(parts.values, 1), parts.values, 0)
    let again = (parts.left * strong).matmul(parts.right.transpose())
    print(matrix.isclose(again, centered).all())          # true

    # The sums of products have the same directions, with the squares of the values.
    let found = linalg.eigh(centered.transpose().matmul(centered))
    print(found.values)                                   # about [25, 0]
    print(matrix.isclose(found.vectors, parts.right).all())       # true

    # Directions at right angles from any columns.
    let line = linalg.qr(m![[1, 0], [1, 1], [1, 2]])
    print(line.r.get([0, 0]))                             # about 1.73, the length of the first column

    # Two random values that move together: `factor` mixes values that do not.
    let factor = try linalg.cholesky(m![[4, 2], [2, 3]])
    print(factor)                                         # about [[2, 0], [1, 1.41]]
    print(factor.matmul(m![0.5, -1.0]))                   # about [1, -0.91]

    match linalg.cholesky(m![[1, 2], [2, 1]]):
        Ok(_) => print('fine')
        Err(problem) => print(problem.message)            # not positive definite
    return Ok(None)
```

## Implementation notes

- `cholesky` works row by row. `qr` uses reflections, as `least_squares` does, without exchanging columns.
  `eigh` makes three diagonals and turns them into one (QL with shifts).
- `svd` uses the bidiagonal reduction and divide-and-conquer algorithm above. Both iterative solvers report a
  diagnostic if their convergence limits are reached.
- The sums of a product use eight places at a time, which the processor can add side by side. Without that, `cholesky`
  took more than twice as long for 1000 rows.
- [#679](https://git.rdenadai.dev/rdenadai/sigil/issues/679) comes first, so that the kernels can use `for`.
- Tests: known matrices, products of the parts against `a`, columns at right angles, Hilbert matrices,
  columns that repeat, values that repeat, units from `1e-200` to `1e200`, and every row of the tables
  above. ASan runs with all of them.

## Alternatives considered

- **LAPACK.** 4 to 7 times faster for 1000 rows, and about 20 times for `svd`. It needs a library of about 45 MB to build and
  to run a program. The signs, the order, NaN, and the check of symmetry would stay our work.
- **C of our own.** The same speed, and one more part of the standard library that is not Sigil.
- **Tuples**, as in NumPy: `let q, r = linalg.qr(a)`. With `svd` everyone has to look up the order. A name
  says it.
- **An option for the full shapes** of `qr` and `svd`. The extra columns are any directions at right angles
  to the others, and few programs need them.
- **`right` as rows**, ready for the product. Then a direction is a column in `eigh` and a row in `svd`.
- **Only the values, as a function of its own.** They cost a part of the time. It can come when somebody
  measures a need.
- **A function that solves with the result of `cholesky`.** `solve` takes many questions at once.

## Decisions

The maintainer approved these design decisions on 2026-12-26.

| Decision | Accepted contract |
|---|---|
| Name and scope of `eigh` | `linalg.eigh(a)` computes the eigenvalues and eigenvectors of a real symmetric matrix. |
| Order and layout | `svd` and `eigh` return values in descending order. Every direction is a column, including the right singular vectors. |
| Signs | The first entry of greatest magnitude in each right singular vector or eigenvector is nonnegative. Apply the same sign adjustment to the paired left singular vector. The diagonal of `r` in QR is nonnegative, and the Cholesky diagonal is positive. For repeated values, test the subspace and reconstruction. |
| Symmetry | `cholesky` and `eigh` check both halves. If they match within the `matrix.isclose` tolerance, use their average. A difference outside that tolerance is a program error. |
| Output precision | The fields of `QR`, `SVD`, and `Eigen` use `Matrix[float64]`. `cholesky` preserves `float32` for a `float32` input. |
| Public API | One matrix argument per decomposition and named fields for the factors. Algorithm selection and workspace belong to the implementation. |
| SVD in the first release | Use Householder bidiagonalization and divide and conquer in Sigil with the optimized kernels of SEP-097. The `11 s` Jacobi result for `1000 × 1000` is the baseline. Require a reproducible speedup on that workload and report peak memory, reconstruction error, orthogonality, and accuracy for small singular values. See [the SVD plan](#faster-svd-for-the-initial-implementation). |
| Existing linear algebra functions | Port `solve`, `inverse`, `determinant`, `rank`, `least_squares`, and `norm` from C to Sigil within SEP-098. Preserve SEP-089's signatures, shape and type rules, numerical thresholds, and diagnostics. Verify numerical and performance parity against the C implementations before removing their entry points. See [the migration plan](#port-the-existing-functions-to-sigil). |
| Algorithms for `rank` and `least_squares` | Use column-pivoted Householder QR in Sigil with each operation's scaling and thresholds from SEP-089. |
| Delivery | Deliver `cholesky`, `qr`, `svd`, and `eigh` together under SEP-098. If implementation uses separate changes, prioritize `svd`. The SEP is complete when the four decompositions and all six ports meet their validation criteria. |

## Not included

- Eigenvalues of a matrix that is not symmetric: they are complex numbers.
- LU as parts, and the matrix that undoes one with several answers (the pseudoinverse).
- Matrices with more than two dimensions as many tables at once. Use a loop.

## Revision history

### Update — 2026-12-28

- Recorded the accepted decomposition design and its linear algebra and matrix product
  prerequisites.
- Set the approval milestone to 2026-12-26. The implementation remains pending.

### Update — 2026-12-30

- Fixed the order of the shape, nonfinite and symmetry checks.
- Said that SEP-095 owns the complex variants, after the real kernels.
