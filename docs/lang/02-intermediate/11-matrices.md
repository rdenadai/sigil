# Matrices

**Status: implemented.**

For other ways to keep values, such as lists, maps, and queues, see
[Collections](01-collections.md#which-one-to-use).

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

`Matrix[T]` holds `byte`, `int8`, `int32`, `int64`, `float32`, `float64`, or `bool`.
For `byte`, see [Byte matrices](#byte-matrices). `Matrix`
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

## Byte matrices

`Matrix[byte]` uses one byte for each element, for images, audio, and large matrices. Only the
compiler written in Sigil has it. Write the type, or name it in a constructor such as
`matrix.zeros[byte]([2, 2])`; it is never inferred, not even from a `list[byte]`. The program is
[`24f-byte-matrices.sl`](../../examples/02-intermediate/24f-byte-matrices.sl).

```sigil
fn main() -> Result[None, Error]:
    let image: Matrix[byte] = m![[10, 200], [30, 40]]
    print(image - 10)        # [[0, 190], [20, 30]]
    print(image.sum())       # 280, an int64
    let wide = try image.convert[int32]()
    print(wide + wide)       # [[20, 400], [60, 80]]
    return Ok(None)
```

| Operation | With bytes |
| --- | --- |
| `+`, `-`, `*` | `Matrix[byte]`; a result below 0 or above 255 stops the program, or is an `Err` from `matrix.add` and the others |
| `/` | `Matrix[float64]` |
| `sum`, `prod`, `cumsum`, `cumprod` | `int64` |
| `mean`, `var`, `std`, `median`, `quantile` | `float64` |
| `matmul` | `Matrix[int32]`; an inner length up to 33025 cannot overflow |
| `negate`, and the mathematical functions | an error: `convert` first |

The other side of an operator is a byte matrix, a `byte`, or a number written in the program
from 0 to 255. Every other type needs `convert`. `convert[byte]()` is checked and neither rounds
nor saturates: write `m.round().clip(0.0, 255.0).convert[byte]()` to do both.
[`std.numbers.stats`](../std/numbers/stats.md) reads byte matrices, and
[`std.numbers.linalg`](../std/numbers/linalg.md) computes them in `float64`.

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
| `transpose()` | a new matrix with the dimensions in reverse order |
| `matmul(other)` | the [matrix product](#matrix-product) |
| `sum()`, `mean()`, ... | see [Sums and other reductions](#sums-and-other-reductions) |
| `both(other)`, `either(other)`, `negated()` | see [Comparisons and masks](#comparisons-and-masks) |
| `sqrt()`, `clip(lower, upper)`, `convert[T]()`, ... | see [Mathematics](#mathematics) |
| `reshape(shape)`, `flip(axis)`, ... | see [Shapes and joins](#shapes-and-joins) |
| `sort(axis)`, `unique()`, ... | see [Order and search](#order-and-search) |

`get` and `set` take one index for each dimension. A wrong index stops the program:

```text
Runtime error: matrix.get: index 5 out of range for axis 0 with length 2
  --> table.sl:9:11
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
  --> table.sl:12:13
```

- Both sides need the same element type. A number written in the program takes the
  type of the matrix; a variable needs a conversion, such as `m * float64(n)`.
- Integers stay integers, and an overflow stops the program. Only `/` gives `float64`.
- An operator makes a new matrix, and so does `m += 1`: another name for the old
  matrix does not see the change.
- `m.negate()` and `m.abs()` change the sign of the elements.
- `*` is never the matrix product; that is [`matmul`](#matrix-product).

When the shapes or the values come from outside, `matrix.add`, `subtract`, `multiply`
and `divide` of [`std.numbers.matrix`](../std/numbers/matrix.md#arithmetic) return a `Result` instead of
stopping the program.

## Matrix product

`a.matmul(b)` multiplies the rows of `a` by the columns of `b`. A vector works on both
sides:

```sigil
fn main() -> None:
    let samples = m![[1, 2], [3, 4], [5, 6]]
    let weights = m![0.5, 1]
    print(samples.matmul(weights))
    print(samples.transpose().matmul(samples))
    print(weights.matmul(weights).get([]))
```

This prints:

```text
[2.5, 5.5, 8.5]
[[35, 44],
 [44, 56]]
1.25
```

Two vectors give a matrix without an axis, and `get([])` reads its only element. With more
than two dimensions, the last two are the matrices, and the others broadcast.
`matrix.matmul(a, b)` returns a `Result` when the shapes come from outside.

## Sums and other reductions

| Method | Result without an axis |
| --- | --- |
| `sum()`, `prod()` | a number of the element type |
| `min()`, `max()` | the smallest or largest element |
| `mean()` | the average: `float64`, or `float32` for `Matrix[float32]` |
| `argmin()`, `argmax()` | the position of the first smallest or largest element, an `int64` |
| `all()`, `any()` | a `bool`, only for `Matrix[bool]` |

With an axis, such as `sum(0)` or `sum(axis=0)`, they reduce that dimension and return a
matrix. The dimension stays with the length 1, so the result broadcasts with the matrix:

```sigil
fn main() -> None:
    let samples = m![[1, 2], [3, 4], [5, 6]]
    print(samples.sum())
    print(samples.mean(axis=0))
    print(samples - samples.mean(axis=0))
    print(samples.max(axis=1))
```

This prints:

```text
21
[[3, 4]]
[[-2, -2],
 [0, 0],
 [2, 2]]
[[2],
 [4],
 [6]]
```

- The sum of an integer matrix keeps the element type, and an overflow stops the program. A
  [byte matrix](#byte-matrices) is the exception.
- A NaN in the elements makes the result NaN, and `argmin` and `argmax` give its position.
- The sum of nothing is 0 and the product 1. The smallest element or the mean of nothing
  stops the program, so check `m.size()` first.

The variance and the standard deviation are `var()` and `std()`, with the same optional
axis. They divide by the number of elements; `std(ddof=1)` divides by one less, as for a
sample. `median()` is the value in the middle, and `quantile(part)` the value below which a part
from 0 to 1 of the elements lies, also with an optional axis. [`std.numbers.stats`](../std/numbers/stats.md) has
more for lists and matrices. `cumsum(axis)` and `cumprod(axis)` keep every step, so the shape stays.

## Comparisons and masks

`==` compares two matrices as a whole and gives one `bool`. To compare each element, use
a function of [`std.numbers.matrix`](../std/numbers/matrix.md#comparisons-and-choices). It gives a *mask*,
a `Matrix[bool]`:

```sigil
import std.numbers.matrix as matrix

fn main() -> None:
    let readings = m![[1.5, -2, 4], [9, 0.25, 16]]
    let high = matrix.greater(readings, 1)
    print(high)
    print(high.both(matrix.less(readings, 10)))
    print(high.any())
    print(matrix.where(high, readings, 0))
```

This prints:

```text
[[true, false, true],
 [true, false, true]]
[[true, false, true],
 [true, false, false]]
true
[[1.5, 0, 4],
 [9, 0, 16]]
```

`both`, `either` and `negated` combine masks; `and`, `or` and `not` are for one `bool`.
`matrix.where` takes each element from its second or third argument. For floats that a
calculation rounded, `matrix.isclose(a, b).all()` is the comparison to use, not `==`.

## Mathematics

`sqrt`, `exp`, `expm1`, `log`, `log1p`, `log2`, `log10`, `sin`, `cos`, `tan`, `asin`,
`acos`, `atan`, `floor`, `ceil`, `trunc`, `round` and `pow(exponent)` are methods of a
matrix of floats, and work as in [`std.numbers.math`](../std/numbers/math.md). `m.clip(lower, upper)`
keeps the elements between two numbers.

`convert` changes the element type. It returns a `Result`, because a value may not fit:

```sigil
from std.numbers.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let readings = m![1.5, 2.25]
    print(try readings.round().convert[int32]())
    print(readings.convert[int32]())
    return Ok(None)
```

This prints:

```text
[2, 2]
Err(MatrixError { reason: Conversion, message: matrix.convert: the value 1.5 at [0] has no exact int32 })
```

## Shapes and joins

```sigil
import std.numbers.matrix as matrix

fn main() -> None:
    let m = m![[1, 2], [3, 4], [5, 6]]
    print(m.reshape([2, 3]))
    print(m.sum(axis=1).squeeze(1))
    print(matrix.concatenate([m, m![[7, 8]]], axis=0))
    print(matrix.stack([m, m], axis=0).shape())
```

This prints:

```text
[[1, 2, 3],
 [4, 5, 6]]
[3, 7, 11]
[[1, 2],
 [3, 4],
 [5, 6],
 [7, 8]]
[2, 3, 2]
```

| Method | Result |
|---|---|
| `reshape(shape)` | the same elements in another shape |
| `permute_axes([1, 0])` | the dimensions in another order |
| `squeeze(axis)` | without a dimension that has the length 1 |
| `expand_dims(axis)` | with a new dimension of the length 1 |
| `flip(axis)` | the axis in reverse |
| `repeat(count, axis)` | each entry of the axis `count` times |
| `diagonal()` | the elements `[0, 0]`, `[1, 1]`, ... of a table |

`concatenate` joins along an axis that exists, and `stack` along a new one. All of them
copy, and none changes `m`.

## Order and search

```sigil
fn main() -> None:
    let m = m![[3, 1, 2], [6, 1, 4]]
    print(m.sort(axis=1))
    print(m.argsort(axis=1))
    let values = m.unique()
    print(values)
    print(values.searchsorted(m![2, 5]))
    print(m![0, 7, 0, 8].nonzero())
```

This prints:

```text
[[1, 2, 3],
 [1, 4, 6]]
[[1, 2, 0],
 [1, 2, 0]]
[1, 2, 3, 4, 6]
[1, 4]
[[1],
 [3]]
```

`sort` and `argsort` need an axis, and put NaN last. `searchsorted` tells how many elements
of a sorted vector come before each value. `nonzero` gives the indices of each element that
is not zero, one row for each. On a mask it finds the true elements.

## Create a matrix with a shape

[`std.numbers.matrix`](../std/numbers/matrix.md#constructors) has the functions that take a shape or a range:

```sigil
import std.numbers.matrix as matrix

fn main() -> None:
    print(matrix.zeros[int32]([2, 2]))
    print(matrix.arange(0, 1, 0.25))
    print(matrix.linspace(0, 1, 5))
```

This prints:

```text
[[0, 0],
 [0, 0]]
[0, 0.25, 0.5, 0.75]
[0, 0.25, 0.5, 0.75, 1]
```

The element type is the one in brackets, or the declared one, or `float64`.

## Lists and arrays

A list or an array becomes a matrix, and a matrix becomes a list or an array, only
when the program asks. Both directions copy, and return a
[`Result`](../03-advanced/03-result.md):

```sigil
import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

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
[`std.numbers.matrix`](../std/numbers/matrix.md#conversions) lists all conversions.

The programs are
[`24-matrices.sl`](../../examples/02-intermediate/24-matrices.sl),
[`24b-matrix-arithmetic.sl`](../../examples/02-intermediate/24b-matrix-arithmetic.sl),
[`24c-matrix-products.sl`](../../examples/02-intermediate/24c-matrix-products.sl),
[`24d-matrix-masks.sl`](../../examples/02-intermediate/24d-matrix-masks.sl) and
[`24e-matrix-shapes.sl`](../../examples/02-intermediate/24e-matrix-shapes.sl).

[Previous: Packages](10-packages.md) | [Intermediate](README.md) | Next: [Dependency injection](12-injection.md)

Designed in: [SEP-059: Numeric Arrays and Matrices](../../proposals/059-numeric-matrices.md), [SEP-087: Statistics](../../proposals/087-statistics.md).
