---
sep: 098
status: proposed
proposed: 2026-12-26
approved:
implemented:
superseded-by:
---

# Decompositions

> **Status:** proposed. Answers [#667](https://git.rdenadai.dev/rdenadai/sigil/issues/667). Extends
> [SEP-089](089-linear-algebra.md).

## Motivation

`std.numbers.linalg` solves equations, but does not show the parts of a matrix. In which direction do
points differ most? Which columns say the same thing twice? How do two values move together? Each
answer comes from one of four well-known ways to split a matrix. SEP-089 left them out, because their
signs needed a rule.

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
| `qr`, `svd`, `eigh` | always have an answer, so no `Result` |
| not square, for `cholesky` and `eigh` | ends the program, as in `solve` |
| not symmetric, for `cholesky` and `eigh` | ends the program. Differences that `matrix.isclose` accepts are rounding, and the average of both numbers is used |
| not two dimensions | ends the program |
| a NaN or an infinity | every number of every part is NaN, as in `solve`. No error |
| a side of length 0 | parts with a side of length 0 |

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
`float64` anyway, and a record has one type for each field. For a smaller one, `convert`. `complex` is a
compile-time error for now. The last digits can differ between computers.

## Our own C, or LAPACK

LAPACK is the library behind NumPy for this. We wrote the four functions as an experiment in plain C, and
compared them with the LAPACK in OpenBLAS 0.3.29. One thread, square matrices, on an Intel i7-8750H with other
work running:

| Rows | `cholesky` | `qr` | `eigh` | `svd` |
|---|---|---|---|---|
| 10 | 1 / 0.6 µs | 2 / 4 µs | 6 / 9 µs | 14 / 16 µs |
| 100 | 0.09 / 0.03 ms | 0.33 / 0.29 ms | 1.0 / 0.8 ms | 5 / 1.4 ms |
| 300 | 1.4 / 0.4 ms | 9 / 3.5 ms | 23 / 8 ms | 135 / 16 ms |
| 1000 | 48 / 11 ms | 0.33 / 0.09 s | 1.3 / 0.28 s | 8.6 / 0.5 s |

Each cell is our C / LAPACK. The parts of our `cholesky`, `qr`, and `eigh` were as exact as numbers of
`float64` allow. For `svd` we compared only the largest value, which was the same in 12 digits.

| | C of our own | LAPACK by SEP-094 |
|---|---|---|
| To install | nothing | OpenBLAS, about 45 MB, for who builds and for who runs the program |
| Speed | within 0.2 ms up to 100 rows, and 4 ms for `svd` | 3 to 5 times faster for 1000 rows, and 17 times for `svd` |
| Code of ours | about 350 lines of C, estimated from the experiment, beside the 413 of SEP-089 | about 200 lines around it: copies, because LAPACK reads columns and overwrites its input, 32-bit sizes, work space, and its error codes |
| Rules of this page | written directly | the signs, the order, NaN, and the check of symmetry stay our work |
| `complex` | a second version of everything | there already |

**Recommendation: C of our own.** Most matrices here have few columns: points, measurements, features. There
it is as fast, and nobody installs anything. The functions do not name a library, so LAPACK can come
later behind the same names. It is worth it when somebody needs 1000 rows many times, or `complex`.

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

- `src/runtime/matrix/` gets a second file. `cholesky` works row by row. `qr` uses the reflections that
  `least_squares` has already, without exchanging columns. `eigh` makes three diagonals and turns them
  into one (QL with shifts). `svd` starts with `qr`, and then turns pairs of columns until all are at
  right angles (Jacobi), which also keeps the digits of small values.
- `svd` of a matrix with more columns than rows takes the transposed matrix, and exchanges `left` and
  `right`.
- Both `eigh` and `svd` repeat a step until nothing changes. A limit ends the program with a message
  and not with a wrong answer. The experiment needed at most 13 rounds of `svd`.
- Tests: known matrices, products of the parts against `a`, columns at right angles, Hilbert matrices,
  columns that repeat, values that repeat, units from `1e-200` to `1e200`, and every row of the tables
  above. ASan runs with all of them.

## Alternatives considered

- **Tuples**, as in NumPy: `let q, r = linalg.qr(a)`. With `svd` everyone has to look up the order. A name
  says it.
- **An option for the full shapes** of `qr` and `svd`. The extra columns are any directions at right angles
  to the others, and few programs need them.
- **`right` as rows**, ready for the product. Then a direction is a column in `eigh` and a row in `svd`.
- **Only the values, as a function of its own.** They cost a part of the time. It can come when somebody
  measures a need.
- **A function that solves with the result of `cholesky`.** `solve` takes many questions at once.

## Decisions

| Question | Recommendation |
|---|---|
| `values` of `eigh` from the largest or from the smallest? | the largest first, as in `svd` |
| Signs | the rule above, so that the same matrix gives the same parts |
| A matrix that is not symmetric | ends the program. NumPy reads one half and says nothing |
| `float32` in the records | no: always `float64` |
| `rank` and `least_squares` by `svd` from now on? | no: they stay as SEP-089 describes them |
| An enum or an option | none is needed |

## Decisions for review

| Question | Recommendation |
|---|---|
| C of our own, or LAPACK? | our own now, and LAPACK later for large matrices and `complex` |
| The name `eigh`? It is short and known from NumPy, but the `h` says little | `eigh`: who needs it will search for that name |
| All four at once? | yes. If one has to wait, `svd` is the most work and the most useful, and `qr` the least asked for |

## Not included

- Eigenvalues of a matrix that is not symmetric: they are complex numbers.
- LU as parts, and the matrix that undoes one with several answers (the pseudoinverse).
- Matrices with more than two dimensions as many tables at once. Use a loop.
