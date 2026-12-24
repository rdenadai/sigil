# Matrices

**Status: partial.** Matrices can be created, read, changed, printed, compared, and
converted, and have arithmetic. `matmul` and sums are not implemented yet; see
[SEP-059](../../proposals/059-numeric-matrices.md).

A matrix holds numbers of one type in one block of memory, with a shape. Write one
with `m![`, without a space:

```sigil
fn main() -> None:
    let m = m![[1, 2, 3], [4, 5, 6]]
    print(m)
    print(m.shape())
    m.set([0, 2], 9.5)
    print(m.get([0, 2]))
```

This prints:

```text
[[1, 2, 3],
 [4, 5, 6]]
[2, 3]
9.5
```

`m![1, 2]` has one dimension, and `m![[[1], [2]]]` has three. Every row must have
the same length. `m` alone is still an ordinary name, as in the program above.

## Element types

`Matrix[T]` holds `int8`, `int32`, `int64`, `float32`, `float64`, or `bool`. `Matrix`
alone means `Matrix[float64]`, and so does a literal without a declared type:

```sigil
fn main() -> None:
    let ids: Matrix[int32] = m![1, 2]
    let flags: Matrix[bool] = m![true, false]
    print(ids.dtype())
    print(flags)
```

An element must fit its type exactly. An `int64` variable needs `float64(value)` to
go into a `Matrix[float64]`, because a large one would be rounded.

## Methods

| Method | Result |
|---|---|
| `shape()` | the length of each dimension, as a `list[int64]` |
| `rank()`, `size()` | the number of dimensions, and of elements |
| `dtype()` | the name of the element type |
| `get(indices)` | the element at `[row, column]` |
| `set(indices, value)` | changes that element |
| `copy()` | an independent matrix |
| `negate()`, `abs()` | a new matrix, see [Arithmetic](#arithmetic) |

`get` and `set` take one index for each dimension. A wrong index stops the program:

```text
Runtime error: matrix.get: index 5 out of range for axis 0 with length 2
```

There is no `len`: use `size()` or `shape()`. An index list written in the call, such
as `m.get([i, j])`, costs nothing: the list is never built.

Two names can hold the same matrix, and a change through one is visible through the
other, as with a [list](01-collections.md). A record or a tuple keeps a frozen copy.
`a == b` is true when the shapes and all elements are equal, and `a is b` when they
are one matrix. A matrix cannot be a map key.

`print` shows a matrix with more than 1000 elements in short, with `...` in the middle.

## Arithmetic

`+`, `-`, `*` and `/` work on every element, with a number or with another matrix:

```sigil
fn main() -> None:
    let prices = m![[10, 20, 30], [40, 50, 60]]
    print(prices * 1.5)
    print(prices + m![1, 2, 3])
    print(prices * m![[1], [10]])
```

This prints:

```text
[[15, 30, 45],
 [60, 75, 90]]
[[11, 22, 33],
 [41, 52, 63]]
[[10, 20, 30],
 [400, 500, 600]]
```

The second and third line *broadcast*: the shapes are lined up at their last dimension,
and a length of 1, or a missing dimension, repeats. So a row fits every row, and a column
every column. Other shapes stop the program:

```text
Runtime error: matrix +: the shapes [2, 3] and [2] do not fit together: axis 1 of the result would need length 3 and 2
```

- Both sides need the same element type. A number written in the program takes the
  type of the matrix; a variable needs a conversion, such as `m * float64(n)`.
- Integers stay integers, and an overflow stops the program. Only `/` gives `float64`.
- An operator makes a new matrix, and so does `m += 1`: another name for the old
  matrix does not see the change.
- `m.negate()` and `m.abs()` change the sign of the elements.
- `*` is never the matrix product.

When the shapes or the values come from outside, `matrix.add`, `subtract`, `multiply`
and `divide` of [`std.matrix`](../std/matrix.md#arithmetic) return a `Result` instead of
stopping the program.

## Create a matrix with a shape

[`std.matrix`](../std/matrix.md) has the functions that take a shape or values:

```sigil
import std.matrix as matrix

fn main() -> None:
    print(matrix.zeros[int32]([2, 2]))
    let halves = matrix.full([3], 0.5)
    print(matrix.ones_like(halves))
```

The element type is the one in brackets, or the declared one, or `float64`.

## Lists and arrays

A list or an array becomes a matrix, and a matrix becomes a list or an array, only
when the program asks. Both directions copy, and return a
[`Result`](../03-advanced/03-result.md):

```sigil
import std.matrix as matrix
from std.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let scores: Matrix[int32] = try matrix.from_list([7, 8, 9])
    let items = try scores.to_list()
    let three: array[int32, 3] = try scores.to_array()
    print(items)
    print(three)
    print(matrix.from_rows([[1, 2], [3]]))
    return Ok(None)
```

The last line prints an `Err`, because the second row is shorter. `to_array` and
`to_nested` need a declared type, which gives the lengths or the depth.
[`std.matrix`](../std/matrix.md#conversions) lists all conversions.

The programs are
[`24-matrices.sl`](../../examples/02-intermediate/24-matrices.sl) and
[`24b-matrix-arithmetic.sl`](../../examples/02-intermediate/24b-matrix-arithmetic.sl).

[Previous: Packages](10-packages.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)

Designed in: [SEP-059: Numeric Arrays and Matrices](../../proposals/059-numeric-matrices.md).
