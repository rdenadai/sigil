# `std.numbers.linalg`: Linear Algebra

**Status: implemented.**

`std.numbers.linalg` finds the `x` in `a x = b`, or the one that comes nearest, and says what a
[matrix](../../02-intermediate/11-matrices.md) is like.

```sigil
import std.numbers.linalg as linalg

fn main() -> Result[None, Error]:
    let a = m![[2, 1], [1, 3]]
    let b = m![3, 5]
    let x = try linalg.solve(a, b)
    print(x)                                          # [0.8, 1.4]

    let points = m![[1, 0], [1, 1], [1, 2]]
    let line = try linalg.least_squares(points, m![1, 3, 5])
    print(line)                                       # about [1, 2]: y = 1 + 2x
    return Ok(None)
```

Run [`38-linear-algebra.sl`](../../../examples/02-intermediate/38-linear-algebra.sl) for a
complete program.

## Equations

```text
fn solve(a: AnyMatrix, b: AnyMatrix) -> Result[Matrix, LinalgError]
fn least_squares(a: AnyMatrix, b: AnyMatrix) -> Result[Matrix, LinalgError]
fn inverse(a: AnyMatrix) -> Result[Matrix, LinalgError]
```

`AnyMatrix` is the name of the module for a matrix of `float64`, `float32`, `int32`, `int8`, or
`byte`.

- `solve` takes a square `a`. `b` has one dimension, or a column for each question, and the answer
  has the same shape. Several questions in one call are faster than one call for each.
- `least_squares` is for more rows than columns, where no `x` fits every row. It gives the one that
  leaves the smallest sum of squares. For a line, `a` has a column of ones and a column with the
  places, as above.
- `inverse` gives the matrix that undoes `a`. For `a x = b`, `solve` is faster and more exact.

Whether there is one answer depends on the numbers, so these three give a `Result`. The error is a
`LinalgError` with a `message`, and it has one cause: the matrix is **singular**, or so close to it
that no digit of the answer would be right. In a singular matrix one row is a sum of the others, as
`[2, 4]` is two times `[1, 2]`.

The unit of a column does not matter: `m![[1, 0], [0, 1.0e-200]]` has an answer. For `solve` and
`inverse` neither does the unit of a row. In `least_squares` a row with larger numbers counts more, so
write all rows in one unit.

## What a matrix is like

```text
fn determinant(a: AnyMatrix) -> float64
fn rank(a: AnyMatrix) -> int64
fn norm(a: AnyMatrix) -> float64
```

- `determinant` says how much larger a shape becomes, and is 0 for a singular matrix. After
  rounding it can be a tiny number instead: ask `rank` or `solve`.
- `rank` is how many rows say something new. What is as small beside the largest value as a rounding
  error counts as nothing.
- `norm` is the length of a vector. For a matrix it is the square root of the sum of all squares.

## Which numbers

- The matrices hold `float64`, `float32`, `int32`, `int8`, or `byte`. A `Matrix[int64]` needs
  `try m.convert[float64]()`, because a `float64` does not hold every one of them.
- The answer is a `Matrix[float32]` when every matrix of the call is one, and a `Matrix[float64]`
  for all others. The compiler knows which one it is. When an argument is a `Union` of both, or the
  function is used as a value, the result holds that `Union`.
- A matrix that is not square, too few rows, and lengths that do not fit are mistakes in the program,
  and end it.
- A NaN or an infinity in `a` makes every number of the answer NaN, and a NaN in `b` those of its
  column. `rank` is an integer, so there they end the program.
- The last digits can differ between computers.

The time grows with the third power of the size: 1000 rows take less than a second, and some
thousand rows some seconds or minutes. Matrices of zeros with a few numbers have no faster way
here.

[Standard library](../README.md)

Designed in: [SEP-089: Linear Algebra](../../../proposals/089-linear-algebra.md).
