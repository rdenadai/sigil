# `std.numbers.matrix`: Create, Join, Compare, and Convert Matrices

**Status: implemented.**

[Matrices](../../02-intermediate/11-matrices.md) explains the type `Matrix[T]` and its
literal `m![...]`, which need no import.
[Collections](../../02-intermediate/01-collections.md#which-one-to-use) says when to use a matrix and when another
collection.

```sigil
import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let table = try matrix.from_flat[int32]([1, 2, 3, 4, 5, 6], [2, 3])
    print(table)
    print(try table.to_rows())
    return Ok(None)
```

This prints the matrix, and then `[[1, 2, 3], [4, 5, 6]]`.

In the signatures below, `T` is the element type. A call can write it, as in
`matrix.zeros[int32]([2, 2])`. Otherwise it is the expected type, as in
`let m: Matrix[int32] = matrix.zeros([2, 2])`, and without one it is `float64`. It
never comes from the values. `V` is the type of the values, which a call never writes.

## Constructors

```text
fn scalar[T](value: T) -> Matrix[T]
fn zeros[T](shape: list[int64]) -> Matrix[T]
fn ones[T](shape: list[int64]) -> Matrix[T]
fn full[T](shape: list[int64], value: T) -> Matrix[T]
fn zeros_like[T](m: Matrix[T]) -> Matrix[T]
fn ones_like[T](m: Matrix[T]) -> Matrix[T]
fn full_like[T](m: Matrix[T], value: T) -> Matrix[T]
fn arange[T](start: T, stop: T, step: T) -> Matrix[T]
fn linspace[T](start: T, stop: T, count: int64) -> Matrix[T]
fn eye[T](size: int64) -> Matrix[T]
```

- `scalar` gives a matrix without dimensions. Read its element with `get([])`.
- A shape can have a zero, as in `[0, 3]`, and at most 32 dimensions.
- The `*_like` functions take the shape and the element type of `m`.
- `arange` counts from `start` by `step`, and leaves out `stop`. `linspace` needs a type of
  floats, and gives `count` of them with `start` and `stop` as the ends.
- `eye` is the identity matrix. `matrix.where(matrix.eye[bool](../n), v, 0)` puts a vector with
  `n` elements on the diagonal.
- A negative dimension, a step of 0, or a shape that does not fit in memory stops the program.

## Joins

```text
fn concatenate[T](matrices: list[Matrix[T]], axis: int64) -> Matrix[T]
fn stack[T](matrices: list[Matrix[T]], axis: int64) -> Matrix[T]
```

`concatenate` joins along an axis that exists: the other lengths must be equal. `stack`
makes a new axis, and all shapes must be equal. An empty list stops the program.

```sigil
import std.numbers.matrix as matrix

fn main() -> None:
    let a = m![1, 2]
    print(matrix.concatenate([a, a, a], 0))
    print(matrix.stack([a, a * 10], 1))
```

This prints:

```text
[1, 2, 1, 2, 1, 2]
[[1, 10],
 [2, 20]]
```

## Arithmetic

The [operators of a matrix](../../02-intermediate/11-matrices.md#arithmetic) and
[`a.matmul(b)`](../../02-intermediate/11-matrices.md#matrix-product) stop the program when there
is no result. These functions do the same work and return an `Err` instead:

```text
fn add[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]
fn subtract[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]
fn multiply[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]
fn divide[T, Q](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[Q], MatrixError]
fn matmul[T, Q](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[Q], MatrixError]
```

`T` is the element type of `a` and `b`. `Q` is the element type of the result, which the compiler
fills in: for `divide`, `T` for floats and `float64` for integers; for `matmul`, `int32` for
[byte matrices](../../02-intermediate/11-matrices.md#byte-matrices) and `T` for the rest. So so `matrix.divide[int32](a, b)` names only `T`. All but `matmul`
take a number in place of a matrix, as in `matrix.add(m, 1)`.

## Comparisons and choices

```text
fn equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]
fn not_equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]
fn less[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]
fn less_equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]
fn greater[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]
fn greater_equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]
fn isclose[T](a: Matrix[T], b: Matrix[T], rtol: float64 = 1e-5, atol: float64 = 1e-8) -> Matrix[bool]
fn is_nan[T](m: Matrix[T]) -> Matrix[bool]
fn is_finite[T](m: Matrix[T]) -> Matrix[bool]

fn minimum[T](a: Matrix[T], b: Matrix[T]) -> Matrix[T]
fn maximum[T](a: Matrix[T], b: Matrix[T]) -> Matrix[T]
fn where[T](mask: Matrix[bool], when_true: Matrix[T], when_false: Matrix[T]) -> Matrix[T]
fn atan2[T](y: Matrix[T], x: Matrix[T]) -> Matrix[T]
```

- They broadcast, and take a number in place of a matrix: `matrix.greater(m, 0)`.
- Shapes that do not fit stop the program. There is no form that returns a `Result`.
- `equal` and `not_equal` also compare masks. `isclose`, `is_nan`, `is_finite` and `atan2`
  need floats.
- `isclose` accepts a distance of `rtol` times the larger of the two magnitudes, or of `atol`.
  NaN is close to nothing.
- `minimum` and `maximum` give NaN when one of the two elements is NaN.

## Conversions

```text
fn from_list[T, V](values: V) -> Result[Matrix[T], MatrixError]
fn from_array[T, V](values: V) -> Result[Matrix[T], MatrixError]
fn from_rows[T, V](rows: V) -> Result[Matrix[T], MatrixError]
fn from_nested[T, V](values: V) -> Result[Matrix[T], MatrixError]
fn from_flat[T, V](values: V, shape: list[int64]) -> Result[Matrix[T], MatrixError]
```

- `from_list` reads one list, and `from_array` one array.
- `from_rows` reads two levels of lists or arrays, and `from_nested` any number.
- `from_flat` reads a list or an array row by row into a shape.

Integers go into any numeric element type, also `byte`, when they fit exactly, and `float32` goes
into `float64`. Other types are an error of the compiler: convert them first.

A matrix has the methods for the other direction:

| Method | Result | Needs |
|---|---|---|
| `to_list()` | `Result[list[T], MatrixError]` | one dimension |
| `to_rows()` | `Result[list[list[T]], MatrixError]` | two dimensions |
| `to_flat_list()` | `Result[list[T], MatrixError]` | |
| `to_array()` | the declared array | one dimension for each `array` in the type |
| `to_nested()` | the declared lists or arrays | one dimension for each level |

`to_array` and `to_nested` read their type from the place of the result: a declared
variable, a return type, an argument, or a field.

```sigil
from std.numbers.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let m = m![[1, 2], [3, 4]]
    let fixed: array[array[float64, 2], 2] = try m.to_array()
    let lists: list[list[float64]] = try m.to_nested()
    print(fixed)
    print(lists)
    return Ok(None)
```

Nested lists cannot hold every shape: `[0, 3]` and `[0, 5]` are both `[]`. Use
`to_flat_list` and `shape`, and then `from_flat`, to get the same matrix back.

## Errors

`MatrixError` has a `reason`, a `MatrixReason`, and a `message`. When `main` returns one, the program
prints `matrix error [Shape]: message`, with the name of the reason, and exits with status 1.

| Reason | Meaning |
|---|---|
| `Ragged` | two rows of one level have different lengths |
| `Conversion` | an integer has no exact value in the element type, or in `float64` for `divide` |
| `Overflow` | the result of an integer operation does not fit in the element type |
| `Rank` | the matrix has another number of dimensions |
| `Length` | an array has another length, or a shape another number of elements |
| `Shape` | a dimension is negative, there are more than 32, or two shapes do not fit together |
| `Size` | the number of elements is too large for any memory |
| `Memory` | there is not enough memory |

Designed in: [SEP-059: Numeric Arrays and Matrices](../../../proposals/059-numeric-matrices.md), [SEP-042: Standard Library Modules](../../../proposals/042-standard-library-modules.md).
