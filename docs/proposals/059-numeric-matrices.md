---
sep: 059
status: implemented
proposed: 2026-12-23
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [numerical-computing]
depends-on: [003, 009, 021]
related: [052, 087, 089]
---

# Numeric Arrays and Matrices

> **Status:** implemented. [Left out](#left-out) names the functions that this proposal
> does not add, and what to write instead. Solvers and decompositions are not part of it.

**Guide:** [Matrices](../lang/02-intermediate/11-matrices.md), [`std.numbers.matrix`](../lang/std/numbers/matrix.md). **Example:** [`24-matrices.sl`](../examples/02-intermediate/24-matrices.sl), [`24b-matrix-arithmetic.sl`](../examples/02-intermediate/24b-matrix-arithmetic.sl), [`24c-matrix-products.sl`](../examples/02-intermediate/24c-matrix-products.sl), [`24d-matrix-masks.sl`](../examples/02-intermediate/24d-matrix-masks.sl), [`24e-matrix-shapes.sl`](../examples/02-intermediate/24e-matrix-shapes.sl), [`24f-byte-matrices.sl`](../examples/02-intermediate/24f-byte-matrices.sl).

## Motivation

Sigil needs a shared numeric foundation for distance functions, fuzzy logic,
statistics, scientific computing, and machine learning. A rectangular numeric
array gives these libraries a common representation and predictable rules for
shape, precision, errors, and ownership. An array with one axis is a vector;
an array with two axes is a matrix; more axes represent higher-rank tensors.

The interface should make a small program easy to write and make costs and
invalid operations visible. NumPy's homogeneous arrays, broadcasting, and
axis-based reductions inform this design. Sigil keeps its own type, ownership,
and error rules.

## Scope

This proposal defines homogeneous N-dimensional numeric arrays and their
foundational operations. Rank, the number of axes, is a runtime property.
Vectors, matrices, and higher-rank tensors use the same `Matrix[T]` type.
Scalar-shaped arrays of rank zero can be created with an explicit constructor;
ordinary numeric scalars remain distinct values. Sparse arrays, automatic
differentiation, GPU execution, and machine-learning models are outside v1.
Distance and fuzzy libraries can depend on this foundation in separate
proposals. Scalar implementations of those libraries do not depend on this
proposal.

## Syntax and construction

`Matrix[T]` is a homogeneous N-dimensional array whose elements have type `T`.
Numeric element types support numeric operations; `Matrix[bool]` represents
a boolean mask for comparisons and selection. The type name covers arrays of any rank, including vectors and
tensors. In this document, "array" means this type unless stated otherwise.
The public name is `Matrix`, consistent with the English names of Sigil
collections and types. It is case-sensitive. `Matrix` is a built-in type name, like
`list`, and needs no import; a declaration of the program may use the name for
something else. The functions are in the module `std.numbers.matrix`.

```sigil
# Explicit element type.
let x: Matrix[int32] = m![[1, 2], [3, 4]]

# Matrix without an element type defaults to Matrix[float64].
let y: Matrix = m![[1, 2], [3, 4]]

# A vector and a tensor with three axes.
let vector = m![1, 2, 3]  # Matrix[float64], shape (3,)
let tensor = m![[[1, 2], [3, 4]], [[5, 6], [7, 8]]]  # shape (2, 2, 2)

# Explicit floating precision.
let z: Matrix[float32] = m![[1.0, 2.0], [3.0, 4.0]]
```

Supported v1 numeric element types are `int8`, `int32`, `int64`, `float32`, and `float64`.
`bool` is supported for boolean masks with logical operations, not numeric
arithmetic. [Byte matrices](#byte-matrices) add `byte`. Other types are future decisions.

> **Accepted change, not implemented:** [SEP-095](095-complex-numbers-as-elements.md) adds `complex`
> elements, with their results and errors, and lets a `float64` value or matrix stand beside complex
> ones without `convert`. Today only the five real types are numeric.

`![...]` already denotes an array literal in the current grammar. A matrix
literal instead starts with the contiguous prefix `m![`. The `m` is a
contextual prefix, not a reserved keyword, so a variable named `m` remains
valid. The parser recognizes the prefix only when the identifier `m`, `!`,
and `[` are adjacent in the source. Whitespace or a newline inside the prefix
is not permitted. Existing `![...]` literals retain their array meaning,
including when nested; they do not become matrices based on context. The
prefix is distinct from the proposed macro call syntax `name!(...)` in
[SEP-027](027-macros.md). A variable named `m` is not read by `m![...]`.

An unannotated `m![...]` is a `Matrix[float64]`. A bare `Matrix` also means
`Matrix[float64]`. This is a specific exception to
[SEP-021](021-generics.md), which otherwise does not allow default type
arguments. It does not introduce default type arguments for other generic
types or user-defined generics. Type checking, signatures, and diagnostics
treat bare `Matrix` as `Matrix[float64]`.

When an array literal appears in a context expecting `Matrix[T]`, including
a binding, argument, return, or field, its elements use `T`. A bare `Matrix` expectation
uses `float64`. If the expected type is not a matrix, ordinary type checking
applies; the literal is not silently converted into an array or list.

```sigil
let m = 7                         # ordinary identifier remains valid
let values = ![[1, 2], [3, 4]]   # an array of lists
let grid = m![[1, 2], [3, 4]]    # Matrix[float64]
```

`std.numbers.matrix` also creates a matrix from nested values available at runtime; see
[Conversions with Sigil collections](#conversions-with-sigil-collections).

The words are not split: `m ![1]`, `m! [1]`, and `m!` have the meaning they had
before, which today is a syntax error. A literal is an expression like any other, so
it can be an argument, an operand, a match arm, or part of a string template.

Nested literals must be rectangular at every depth. Siblings have the same
shape and all leaves occur at the same depth. A known ragged or mixed-depth
literal is a compile-time error (`E0397`), and so are a spread, whose length the
literal could not show, and more than 32 dimensions. Construction from runtime data returns a
`Result` with a shape or conversion error. Shape is an ordered sequence of
nonnegative dimensions, and rank is the length of that sequence.

`m![]` has shape `(0,)`, `m![[], []]` has shape `(2, 0)`, and
`m![[], [1]]` is invalid. An empty dimension cannot reveal later dimensions
from nested data alone. Shape-taking constructors can represent shapes such
as `(2, 0, 4)` without inventing elements. A rank-zero array has shape `()`
and contains one element; it is created by an explicit scalar-array
constructor, not by `m![...]`.

Literal elements are checked in the expected element type. Nonliteral values
are converted only under the ordinary safe implicit-conversion rules of
[SEP-003](003-primitive-types.md) and [SEP-004](004-operators.md). A conversion
that can lose precision, including a general `int64` to `float64` conversion,
requires an explicit conversion. Defaulting the element type to `float64` does
not silently round arbitrary `int64` values. Out-of-range literals and
conversions are diagnosed under the existing numeric rules.

The expected type reaches a literal inside `Option`, `Result`, `Union`, a list, a
map, a tuple, a field, a default, a return, and a parameter. An element is stricter
than an ordinary assignment: `int32` or `int64` to `float32`, and `int64` to
`float64`, need an explicit conversion, because those can round. An integer literal
must be exact in the element type. The same rule holds for the value of `set`,
`scalar`, `full`, and `full_like`. A `bool` element only takes a `bool`, so a mask
needs its type: `let mask: Matrix[bool] = m![true, false]`.

## API

The vocabulary is informed by NumPy and the Array API standard, and is smaller: a
function that is one short expression of the others is [left out](#left-out).

`Matrix` and constructors without an explicit type use `float64`. An
operation on an existing typed array follows its element-type rules; a
`*_like` constructor preserves the source element type and shape unless the
caller explicitly specifies a different type. This is not an implicit
promotion of all existing matrices to `float64`.

### Creation

- `matrix.from_nested(values)` validates and copies rectangular nested data,
  returning `Result[Matrix[T], MatrixError]`. `matrix.from_rows(rows)` is a
  two-dimensional convenience form with the same checked contract.
- `matrix.scalar(value)` creates an explicit rank-zero array.
- `matrix.zeros(shape)`, `matrix.ones(shape)`, and `matrix.full(shape, value)`
  create arrays of the requested shape.
- `matrix.zeros_like(m)`, `matrix.ones_like(m)`, and
  `matrix.full_like(m, value)` use the shape and element type of `m`.
- `matrix.arange(start, stop, step)` creates a one-dimensional half-open
  sequence.
- `matrix.linspace(start, stop, count)` creates `count` evenly spaced floats,
  including both endpoints when `count > 1`. With `count == 1` it contains
  `start`; with `count == 0` it is empty. Negative counts are errors.
- `matrix.eye(size)` creates an identity matrix, which is square. `matrix.eye[bool](n)`
  is a mask of its diagonal.

A typed constructor writes the element type in brackets:
`matrix.zeros[int32]([2, 3])`. Without it, the expected type decides, and without
one the element type is `float64`. It never comes from the values:
`matrix.full([2], 1)` is a `Matrix[float64]`, as `m![1, 1]` is. The `*_like` forms
take the element type of `m`. Of this group only `from_nested`
and `from_rows` return a `Result`; the others return the matrix, and stop the program
for a negative dimension, too many elements, or a failed allocation. No uninitialized
`empty` constructor is exposed in v1.

The elements of `arange` are `start + i * step`, for as long as they are before `stop`. All
three arguments are required. As with `range`, a step in the wrong direction gives an
empty matrix, and a step of 0 stops the program, as do an infinity and NaN. For floats
each element is computed from `start` and rounded once, and the test uses the rounded
value, so `stop` is never an element: `arange(1, 1.3, 0.1)` has three elements, and four in
NumPy. Use `linspace` when an exact count matters.

### Inspection and conversion

- `m.shape()`, `m.rank()`, `m.size()`, and `m.dtype()` report the dimensions,
  axis count, element count, and element type.
- `m.get(indices)` and `m.set(indices, value)` read or write a scalar using
  exactly one index per axis. `set` is an explicit mutation.
- `matrix.from_list(values)` and
  `matrix.from_array(values)` construct a rank-one matrix from a Sigil list
  or fixed array, with checked conversion.
- `m.to_list()` returns an independent list for a rank-one matrix.
  `m.to_array()` targets a fixed-size array whose length is known at compile
  time; both operations report a shape error on mismatch.
- `m.to_nested()` and `matrix.from_nested(values)` convert nested collections
  with an explicitly known target depth; see the conversion contract below.
- `m.to_flat_list()` and `matrix.from_flat(values, shape)` provide a lossless
  shape-aware path for arrays of any rank.
- `m.copy()` returns independent storage. `m.convert[T]()` converts the element
  type and returns a `Result`.

A shape and an index sequence are a `list[int64]`, and every count is an `int64`:
`matrix.zeros([2, 3])`, `m.get([i, j])`. `m.shape()` returns a new list. An index
list written in the call never becomes a list: the program checks and uses its values
in place, so a loop over elements does not allocate. `dtype()` returns the name of
the type, such as `'float64'`. There is no `m[i, j]` in v1.

`convert` has no rounding policy, because the functions `round`, `floor`, `ceil`, and
`trunc` already choose one: `try m.round().convert[int32]()`. A value that the new type
cannot hold gives an `Err` with the reason `Conversion`: a fraction, NaN, or a number out
of range for an integer type, and an integer that a float type cannot hold exactly.
Between floats the result is the nearest value, as for `float32(x)`; only a finite
number that is too large for `float32` is an error. A mask converts to 0 and 1. A
number does not convert to `bool` (`E0307`): `matrix.not_equal(m, 0)` says what is true.

`m.len()` and `len(m)` are errors that name `size()` and `shape()`: NumPy's `len` is
the first dimension, while `len` of every Sigil collection counts its elements, so
either answer would surprise someone.

`print`, `string` templates, and a matrix inside another value show nested brackets,
with each row on its own line and no padding: `[[1, 2],` and then ` [3, 4]]`. A
matrix of rank zero shows its element. A matrix with more than 1000 elements shows
the first and the last three of each axis longer than six, with `...` between them,
and only the first entry of the axes before the last four.

### Conversions with Sigil collections

This amendment was accepted on 2026-12-23, and is implemented. `list[T]`, fixed-length `array[T, N]`, and `Matrix[T]`
remain distinct types. Conversions are explicit and copy elements into
independent storage. There is no implicit reinterpretation or shared mutable
view.

A conversion succeeds only when the source shape, target length, and element
values satisfy the requested target type and the selected conversion policy.
An unsupported conversion or statically known incompatible type is a compile-
time diagnostic. When validity depends on runtime data, the checked conversion
returns `Err` for a rank or length mismatch, ragged input, invalid numeric
value, unrepresentable value, prohibited precision loss, or size/allocation
failure where recoverable. It never silently truncates elements, changes shape,
or returns a partially converted collection. The error identifies the reason
and, where available, the offending index and expected versus actual shape or
type. Explicit conversion policies may permit documented rounding; a default
conversion does not silently lose precision.

- `matrix.from_list(values)` accepts `list[T]` and produces a rank-one matrix.
  `matrix.from_array(values)` accepts `array[T, N]` and produces shape `(N,)`.
  Both return `Result` so conversion, size, and allocation errors are visible.
- A context explicitly expecting `Matrix[T]` or an explicit typed constructor
  selects `T`; without an element type the result is `Matrix[float64]`. Existing
  explicit-conversion rules still apply, including the prohibition on silent
  precision loss. A fixed array containing unsupported element types is rejected.
- `matrix.from_rows(rows)` accepts supported two-dimensional nested lists or
  arrays and returns `Result` after checking rectangularity. `from_nested`
  extends the same rule to a statically known nesting depth. Mixed collection
  forms are supported only where the compiler can type them and verify a
  consistent element type. A ragged input is an error.
- `m.to_list()` returns `Result[list[T], MatrixError]` for rank one. For
  rank two, `m.to_rows()` returns `Result[list[list[T]], MatrixError]`.
  A requested rank that does not match is an error; neither operation flattens
  implicitly. For an arbitrary rank, `m.to_flat_list()` returns a row-major
  `Result[list[T], MatrixError]` and `m.shape()` provides the shape separately.
- `matrix.from_flat(values, shape)` checks nonnegative dimensions, element
  count, numeric conversion, and size overflow. It preserves zero-sized and
  rank-zero shapes. A rank-zero shape requires one element. Shape and flat
  data together can round-trip shapes such as `(0, 3)` and `(2, 0, 4)`.
- `m.to_array()` targets `array[T, N]` where `N` is known at compile time.
  It returns a `Result` and requires rank one and runtime length equal to `N`.
  Nested fixed arrays, such as `array[array[T, 3], 2]`, need one dimension for each
  level, and the length of every dimension is checked.

`to_array()` and `to_nested()` take the target from the expected type: the type of a
variable, a return, an argument, or a field, also through `try` and inside `Option`
and `Result`. Without one the call is an error (`E0373`) that shows such a
declaration. The target of `to_nested()` can mix lists and arrays. Its element type
must be the one of the matrix; these methods do not convert elements.

```sigil
import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let source: list[int32] = [1, 2, 3]
    let vector: Matrix[int32] = try matrix.from_list(source)
    let copy = try vector.to_list()
    let fixed: array[int32, 3] = try vector.to_array()
    let flat = try vector.to_flat_list()
    let restored: Matrix[int32] = try matrix.from_flat(flat, vector.shape())
    print(restored == vector)
    return Ok(None)
```

The functions read integers (`byte`, `int8`, `int32`, `int64`) into every numeric
element type. The values come from outside the program, so it checks each one, and an
integer that the element type cannot hold exactly is an `Err`. `float32` values go
into `float64`. A conversion that could lose a fraction, and one between numbers and
`bool`, is a compile-time error (`E0307`). Float literals in the argument are read in
the element type.

`MatrixError` is a record with a `reason` and a `message`, like `IoError`, and `main` can
return it. [SEP-061](061-errors-of-the-standard-library.md) lists the reasons. The message names the function, the index, and the shapes:
`matrix.from_rows: the row at [1] has length 1, but the first row has length 2`.
A program that uses matrices knows the type without an import of `std.numbers.matrix`.

[SEP-009](009-collections.md) has no other conversion from runtime data to
`array[T, N]`. Runtime values are still not permitted as array type lengths, and
`![...]` literals do not change.

A nested list cannot encode dimensions after its first empty dimension. For
example, both shapes `(0, 3)` and `(0, 5)` produce empty outer rows. `to_rows`
can return an empty list, but reconstructing the same shape requires the shape
separately. `from_flat` with explicit shape provides the unambiguous round trip.
Rank-zero arrays do not become rank-one lists implicitly; use the scalar
accessor or explicitly flatten when that is intended.

### Shape and arrangement

- `m.reshape(shape)` returns a copy with the same elements and a new shape. The shape
  must have the same number of elements, and no length is computed from the others.
- `m.transpose()` returns a copy with axes reversed; `m.permute_axes(axes)`
  returns a copy with an explicitly specified axis permutation.
- `matrix.concatenate(matrices, axis)` joins a list of matrices along an existing axis,
  while `matrix.stack(matrices, axis)` creates a new axis.
- `m.squeeze(axis)` removes an explicitly selected axis of length one;
  `m.expand_dims(axis)` inserts a new axis of length one before the axis with that number,
  or after the last one.
- `m.flip(axis)` returns a copy with the selected axis reversed.
- `m.repeat(count, axis)` repeats each entry along the axis: `[1, 2]` twice is
  `[1, 1, 2, 2]`.
- `m.diagonal()` returns the elements `[0, 0]`, `[1, 1]`, and so on of a matrix with two
  axes, as a rank-one copy.

The matrices of `concatenate` have equal shapes except at the axis, and those of `stack`
have equal shapes. Nothing broadcasts. An empty list has no element type and no shape, so
it stops the program, as every shape does that does not fit. A literal `m![...]` in a
written list takes the element type of a matrix variable next to it, or the expected one.

Shape products, permutations, axis bounds, and allocations are validated.
Except for explicit `set`, these operations return independent storage in v1.
This may use more memory than NumPy views; the ownership is predictable.
Advanced slicing and mutable views remain separate decisions.

### Element-wise arithmetic and mathematics

- `+`, `-`, `*`, and `/` apply element by element, as do their named checked
  counterparts `matrix.add(a, b)`, `subtract`, `multiply`, and `divide`, which
  return a `Result`. `m.negate()` and `m.abs()` operate
  element-wise.
- `matrix.minimum(a, b)`, `matrix.maximum(a, b)`, and
  `m.clip(lower, upper)` select or bound values element by element.
- `m.sqrt()`, `m.exp()`, `m.expm1()`, `m.log()`, `m.log1p()`, `m.log2()`,
  and `m.log10()` provide common numerical functions; `m.pow(exponent)` is an
  element-wise power.
- `m.sin()`, `m.cos()`, `m.tan()`, `m.asin()`, `m.acos()`, and `m.atan()`
  operate in radians. `matrix.atan2(y, x)` takes two operands that broadcast.
- `m.floor()`, `m.ceil()`, `m.trunc()`, and `m.round()` round to an integer and keep
  the element type; `round` sends ties to the even integer.

Element-wise binary operations use the broadcasting and element-type rules
below. Integer overflow follows Sigil's checked semantics. Floating-point
operations follow documented scalar behavior.

The mathematical functions take a matrix of `float32` or `float64`; an integer matrix is
an error (`E0300`) that names `convert`. Each element is the result of the function with
the same name in [`std.numbers.math`](../lang/std/numbers/math.md): NaN gives NaN, `sqrt(-1)` and `log(-1)`
are NaN, and `log(0)` is negative infinity. A `float32` goes through `float64` and is
rounded once. `clip` keeps NaN, and stops the program when `lower` is above `upper` or
one of them is NaN.

The functions of `std.numbers.matrix` with two operands take a number in place of a matrix, as
the operators do: `matrix.maximum(m, 0)`. The number stands for `matrix.scalar(0)`, and a
literal takes the element type of the matrix. `matmul` takes two matrices.

### Comparisons, masks, and selection

- `matrix.equal`, `not_equal`, `less`, `less_equal`, `greater`, and
  `greater_equal` compare broadcast-compatible arrays element by element.
- Comparisons return `Matrix[bool]`, using the same shaped array type. They have no
  operator to stand beside, so they return the matrix and not a `Result`, and stop the
  program when the shapes do not fit. `minimum`, `maximum`, `atan2`, and `where` do the
  same. `equal` and `not_equal` also compare masks. NaN is not equal to, less than, or
  greater than anything. The methods
  `mask.both(other)`, `mask.either(other)`, and `mask.negated()` combine masks, and
  the reductions `all()` and `any()` read them.
- `a == b` is not one of these: it is one `bool`, as for a list. It is true when the
  shapes and all elements are equal. `NaN` is not equal to itself and `-0.0` equals
  `0.0`, as for numbers. Two matrices of different element types cannot be compared.
  `a is b` asks whether both names hold the same matrix.
- `matrix.where(mask, when_true, when_false)` selects between explicitly
  supplied values using broadcasting. Both value operands follow the element
  type rules below. The mask broadcasts too. With two literals the element type is the
  expected one, or `float64`.
- `matrix.is_nan(m)` and `matrix.is_finite(m)` return a mask for a matrix of floats,
  as the functions of `std.numbers.math` do for a number.
- `matrix.isclose(a, b, rtol=1e-5, atol=1e-8)` returns a mask for floats, and `all()`
  reduces it to one `bool`. An exact comparison of two matrices is `a == b`.

Two elements are close when their distance is at most `rtol` times the larger magnitude, or
at most `atol`. So `isclose(a, b)` is `isclose(b, a)`, which NumPy does not promise. Equal
infinities are close, an infinity is close to nothing else, and NaN is close to nothing. A
negative or NaN tolerance stops the program.

`Matrix[bool]` uses the same storage, ownership, shape, and broadcasting
contracts. Numeric arithmetic on booleans is not defined.
Mask-based indexing is not part of v1; `where` constructs a new result.

### Reductions and cumulative operations

- `m.sum(axis)`, `prod(axis)`, `min(axis)`, `max(axis)`, and `mean(axis)`
  reduce all elements when `axis` is omitted or the specified axis otherwise.
  Axis reductions keep that axis with size `1` and return a `Matrix`.
- `m.argmin(axis)` and `m.argmax(axis)` return indices of extrema with a
  documented tie rule and index type.
- `m.cumsum(axis)` and `m.cumprod(axis)` return arrays of the same shape. The axis is
  required, also for a vector.
- `m.var(axis, ddof)` and `m.std(axis, ddof)` provide variance and standard
  deviation. Both arguments are optional.
- `m.median(axis)` and `m.quantile(part, axis)` give the value in the middle, or at a part
  from 0 to 1 of the sorted values ([SEP-087](087-statistics.md)). The axis is optional.

Shape and axis rules are defined below, and the rules for NaN, empty input, and
accumulation under [Element types and results](#element-types-and-results). The variance
is the sum of the squared distances from the mean, divided by the number of elements less
`ddof`. `ddof` is 0 without an argument, and 1 gives the variance of a sample. The program
stops when there are not more than `ddof` elements. The result has the type of the mean.
The work is done in `float64`, and rounded once for a `float32` matrix.

### Searching and ordering

- `m.sort(axis)` returns a sorted copy; `m.argsort(axis)` returns indices for
  the chosen axis as `int64`. Both are stable, and put NaN last. The axis is
  required. Unlike `sort` of a list, neither changes the matrix.
- `m.unique()` returns the distinct numbers as a rank-one matrix, from the smallest to the
  largest. All NaN count as one, which comes last, and `-0.0` equals `0.0`.
- `m.nonzero()` returns a `Matrix[int64]` with one row of indices for each element that is
  not zero, or is true, in row-major order. Its shape is `(count, rank)`.
- `m.searchsorted(values)` returns, for each element of the matrix `values`, how many
  elements of `m` come before it, in the order of `sort`. That is the first position where
  the value can go. `m` has one axis and must be sorted; the program does not check that,
  because it would cost more than the search.

No operation mutates its input unless its name and contract explicitly say so.
Avoid implementing duplicate generic collection algorithms where the existing
iterator and collection APIs suffice; coordinate with #346.

### Linear algebra

- `a.matmul(b)` is matrix multiplication over the last axes, with batched and
  vector rules below. `matrix.matmul(a, b)` returns a `Result`.
- Norms, `solve`, `lstsq`, determinants, and decompositions are outside this proposal.
  Issue #373 discusses them, and is not approved.

### Left out

Each of these is a short expression, so it has no name of its own:

| NumPy | Sigil |
|---|---|
| `flatten(m)` | `m.reshape([m.size()])` |
| `outer(a, b)` | `a.expand_dims(1) * b` |
| `trace(m)` | `m.diagonal().sum()` |
| `diag(v)` | `matrix.where(matrix.eye[bool](v.size()), v, 0)` |
| `tile(m, 3)` along an axis | `matrix.concatenate([m, m, m], axis)` |
| `broadcast_to(m, [2, 3])` | `m * matrix.ones([2, 3])` |
| `allclose(a, b)` | `matrix.isclose(a, b).all()` |

`broadcast_to` is rarely needed, because every operation with two matrices broadcasts.
`meshgrid` is left out too: with broadcasting, `x + y.expand_dims(1)` computes a function of
two axes without the grids.

### Numeric pipeline example

```sigil
import std.numbers.matrix as matrix

fn main() -> None:
    let samples = m![[1.0, 2.0], [3.0, 4.0]]
    let weights = m![0.5, 1.0]
    let scaled = samples * weights        # shape (2, 2), broadcasts along rows
    let scores = samples.matmul(weights)  # shape (2,)
    let average = scores.mean()           # a number
    let mask = matrix.greater(samples, 2.0)
    let filtered = matrix.where(mask, samples, 0.0)  # a new matrix, shape (2, 2)

    let left = m![[[1, 2], [3, 4]], [[2, 0], [0, 2]]]
    let right = m![[1], [1]]
    let products = left.matmul(right)     # shape (2, 2, 1)
    print(`{scaled} {average} {filtered} {products}`)
```

### Shared error and mutation contract

Construction from external or runtime data, including `matrix.from_rows` and
`matrix.from_nested`, returns `Result` for invalid shape or conversion. The
constructor must identify a ragged input rather than returning partial data.

An operator such as `a + b` stops the program on incompatible shapes with a
clear runtime error identifying the operation and the operand shapes. This is
the same program-stopping convention used for integer overflow. A shape mismatch provable at compile time is a diagnostic. Checked
function forms for shape-sensitive operations return `Result`, so a caller can
handle incompatible external data without invoking an operator that stops the
program. For example, `matrix.add(a, b)` returns a
`Result[Matrix[T], MatrixError]`, while `a + b` stops the program on a shape
mismatch. Methods such as `get` stop the program too, and the `std.numbers.matrix` function
with the same purpose returns the `Result`. No failure may silently
truncate an operand or return a partial result.

Operations producing a new array own independent storage in v1; only
explicitly mutating operations such as `set` change an existing value.

## Semantics

### Storage and indexing

Elements use contiguous row-major storage in v1, with the final axis varying
fastest. A scalar access supplies exactly one index per axis; rank-zero arrays
use an empty index sequence. Indices start at zero. Negative indices and
out-of-bounds indices are errors. Size and offset arithmetic are checked
before allocation or access. One allocation holds the reference count, the shape, and
the elements. A shape whose element count or allocation size cannot be represented is an error.

The dimensions are runtime values in v1. The compiler may diagnose a
statically known mismatch, but a successful check does not replace runtime
validation for dynamic shapes. Static shape types are not required by this
proposal.

### Element types and results

`Matrix` means `Matrix[float64]`, not an inference from the first element.
An explicit `Matrix[T]` selects `T` for all elements. Constructors without an
explicit element type also use `float64`. This rule is local to matrices and
does not change `float` as the existing alias for `float32`.

An element-wise operation on two arrays of the same element type preserves
that type, except division and mean as described below. For mixed element types, v1
requires an explicit conversion to a common type. Scalar operands use the
same rule, except a numeric literal can take the array element type when it is
representable. Explicit conversions must state the target type and report or
trap on invalid conversion according to the chosen checked API.

Integer addition, subtraction, multiplication, and integer matrix products
follow Sigil's checked integer overflow rules. Integer `/` produces
`Matrix[float64]`; mean returns `float64` for integer inputs. Conversion of an
integer that cannot be represented exactly in `float64` is an error in these
operations. For `float32` and `float64`, arithmetic follows the corresponding
scalar rules, including NaN, infinity, signed zero, and division by zero.
Optimizations may not silently enable reassociation or fast-math.

A sum adds in row-major order in the element type, and integer overflow is checked.
For mean, `float32` and `float64` inputs use their respective element type. `/` and
mean check while the program runs that each `int64` is exact in `float64`; one that
is not stops the program.

`sum`, `prod`, `mean`, `min`, `max`, `minimum`, and `maximum` give NaN when an element
is NaN. `argmin` and `argmax` return the first extreme, or the first NaN, as `int64`.
For empty input, `sum` is 0, `prod` is 1, `all` is true, and `any` is false; `min`,
`max`, `mean`, `argmin`, and `argmax` are errors.

### Element-wise operations and broadcasting

`+`, `-`, `*`, and `/` apply element by element. Multiplication never means
matrix multiplication. Matrix multiplication is written `a.matmul(b)`.

A numeric scalar applies to each element. Two arrays broadcast by aligning
shapes from the right. A missing leading dimension is treated as `1`. Aligned
dimensions are compatible when equal or when one is `1`; the result dimension
is the other dimension. Equal zero dimensions remain zero, and `0` with `1`
yields `0`. Other combinations are incompatible. A rank-zero array has shape
`()` and broadcasts like a scalar array. A mismatch is diagnosed statically
when known and fails at runtime otherwise. Rank-zero and rank-one arrays use
the same result-type and ownership rules as higher-rank arrays.

```text
(2, 3) + (3,)       -> (2, 3)
(2, 1) + (1, 3)     -> (2, 3)
(4, 2, 3) + (1, 3)  -> (4, 2, 3)
(0, 3) + (1, 3)     -> (0, 3)
(2, 3) + (2, 2)     -> error
```

A numeric literal takes the element type of the matrix and must fit it exactly, as an
element of `m![...]` must. A literal `m![...]` next to a matrix takes its element type
too, and two literals take the one of the expected type. Everything else needs the same
element type on both sides, also a scalar: `m * n` with a `Matrix[float64]` and an
`int32` is an error (`E0300`). A mask, a junction of matrices, and a `Matrix[T]` whose
`T` is a type parameter have no arithmetic. The other operators, such as `//`, `**`,
`<`, and the prefix `-`, do not take a matrix.

The compiler reports two shapes that are written in the expression and do not fit
(`E0398`), also in `matmul` and in the functions of `std.numbers.matrix`. For all others the program checks, and stops with a message such as
`matrix +: the shapes [2, 2] and [3] do not fit together: axis 1 of the result would
need length 2 and 3`. An integer overflow names the element and both values:
`matrix +: integer overflow at [0, 1]: 100 + 28 does not fit in int8`. `matrix.add` and
the others return the same message in an `Err`. Division by zero follows the scalar
rules: an infinity or NaN while the program runs, and an error for a literal zero.

`m += x` means `m := m + x`. It gives the variable or the field a new matrix, which can
have a larger shape, and every other name keeps the old one. It must keep the element
type, so `/=` on an integer matrix is an error. An operator writes its result into an
operand only when that operand is a temporary value that nothing else holds.

Broadcasting must not copy expanded operands merely to repeat them. The
result still requires storage unless the language later offers an explicit
output operation. Ordinary lists and arrays are not implicitly converted into
`Matrix`; conversion requires an explicit constructor.

### Matrix multiplication

`matmul` follows the shape rules below. Rank-zero operands are errors.

- `(k,)` with `(k,)` returns a matrix of rank zero, whose only element is
  `a.matmul(b).get([])`. The number of axes is known only while the program runs, so
  the type of the result cannot depend on it.
- `(m, k)` with `(k,)` returns shape `(m,)`.
- `(k,)` with `(k, n)` returns shape `(n,)`.
- `(m, k)` with `(k, n)` returns shape `(m, n)`.
- Higher-rank inputs use their final two axes as matrices. Leading axes are
  broadcast. A rank-one operand is temporarily promoted to a row or column
  for multiplication and its added axis is removed from the result.

Mismatched inner dimensions and incompatible leading axes are errors. Empty
dimensions follow the same shape rule. A zero-length inner dimension produces
the additive identity. Both operands use the same element type unless
converted explicitly. Integer overflow and floating-point rules above apply
to products and accumulation. For example, `(2, 2, 3).matmul((1, 3, 4))`
returns shape `(2, 2, 4)`.

`a.matmul(b)` stops the program when there is no result, and `matrix.matmul(a, b)`
returns a `Result`. Each element starts at zero and adds its products from the first to
the last; an integer sum is checked after each of them. A product and the addition
after it are rounded separately on every processor. There is no `matrix.dot`: `matmul`
of two vectors is that product.

### Ownership and mutation

An array has a fixed shape and owns its contiguous element storage. Passing
or assigning the value follows Sigil's ordinary managed collection rules.
Aliases observe mutation of the same array. `copy()` creates independent
storage. Arithmetic, `reshape()`, and `transpose()` create new arrays in v1.
This avoids implicitly exposing a mutable view.

Indexing and slicing are separate decisions. `get` returns a scalar value;
no implicit slice or partial-index view is introduced in v1. If views are added
later, their aliasing, lifetime, mutation, and interaction with frozen records,
effects, workers, and foreign calls require an explicit contract.

A matrix in a list, map, class field, module variable, closure, generator, `Task`, or
junction is the same matrix, and a change is visible everywhere. A record and a tuple
keep a frozen copy, as for a list, and `set` on it stops the program. A matrix can
change, so it cannot be a map key or a set element (`E0305`). An `extern 'C'` function
cannot take or return one in v1. Another worker gets a copy, as of a list
([SEP-045](045-workers-and-isolates.md)).

### Reductions and axes

An axis names the dimension being reduced. A reduction with an explicit axis
returns a `Matrix` and keeps the reduced axis with length `1`. In a
two-dimensional array of shape `(rows, columns)`, reducing axis `0` returns
shape `(1, columns)` and reducing axis `1` returns `(rows, 1)`. In an
N-dimensional array, reducing axis `i` replaces that dimension with `1` and
leaves every other dimension in place. Reducing the sole axis of a rank-one
array returns shape `(1,)`. A reduction without an axis returns a scalar
numeric value. Invalid or negative axes are errors. The existing explicit
`m.squeeze(axis)` operation can remove a length-one axis when desired.

```text
m = m![[1.0, 2.0], [3.0, 4.0]]
column_means = m.mean(axis=0)  # Matrix with shape (1, 2): [[2.0, 3.0]]
centered = m - column_means    # shape (2, 2), broadcasts along rows
row_means = m.mean(axis=1)     # Matrix with shape (2, 1)
```

Axis-based mask reductions follow the same shape rule and return `Matrix[bool]`;
without an axis they return a scalar `bool`. Axis-based `argmin` and `argmax`
return a `Matrix` of the selected index type with the same kept-axis shape;
without an axis they return a scalar index. An index is an `int64`: with an axis it is a
position along that axis, and without one a position in row-major order.

The call decides the type: `m.sum()` is a number and `m.sum(0)` a matrix. An axis can be
any `int64`; one that the matrix does not have stops the program. `min`, `max`, `mean`,
`argmin`, and `argmax` also stop it when an element of the result would have nothing to
reduce, so `max(1)` of the shape `[0, 3]` is an empty matrix and `max(0)` an error. The
mean of integers adds them as `float64`. The sum of an `int8` matrix is an `int8`, and an
overflow stops the program. Reductions have no form that returns a `Result`. `all` and `any` are
keywords for junctions, and after a dot they are names.

## Errors and diagnostics

The design distinguishes incompatible shapes, ragged input, out-of-bounds indices,
invalid dimensions, size overflow, allocation failure, invalid numeric conversion, and
undefined reductions. A checked function returns `MatrixError`, whose `reason` names the
kind. Where the program stops, the message on stderr names the operation, the index,
and the shape, and the next line the position of the call, except for a call through a
function value:

```text
Runtime error: matrix.get: index 5 out of range for axis 0 with length 2
  --> table.sl:9:11
Runtime error: matrix.set: got 1 index for the shape [2, 3]
  --> table.sl:10:5
Runtime error: matrix.zeros: dimension 0 is negative in the shape [-1]
  --> table.sl:11:11
```

No error path may expose uninitialized elements or leak partially constructed
storage.

## Implementation stages

All stages are implemented.

1. Specify type resolution and the contextual `m![` prefix without changing
   existing `array` behavior. Cover adjacency, variables named `m`, ragged
   literals, ranks one through three, and typed and inferred literals. Add
   lexer/parser/analyzer tests and grammar updates where needed.
2. Implement checked storage, constructors, rank, arbitrary shape, indexing,
   mutation, and cleanup. Cover rank zero, empty shapes, aliasing, records,
   closures, and allocation failures with native and AddressSanitizer tests.
3. Implement element-wise operations, scalar operations, broadcasting, and
   checked integer arithmetic. Compare small reference vectors with NumPy.
4. Add `matmul`, transposition, and reductions with explicit axis and empty
   input rules. Measure realistic workloads and verify optimized builds.
5. Add creation and conversion helpers, then shape/arrangement operations,
   masks and selection, common mathematical functions, cumulative operations,
   searching and ordering as independently reviewable groups. Define the
   unresolved contracts above before implementing each group.
6. Publish runnable examples and user-guide documentation for each delivered
   group. Add property tests for shape, arithmetic, copying, masking, and error
   invariants. Future `distance` and `fuzzy` modules integrate through separate
   proposals.

Performance work must compare a contiguous matrix against equivalent nested
collections on fixed workloads. Filling and adding a 1000 x 1000
`Matrix[float64]` twenty times with `set` and `get`, 40 million accesses, took 0.26
seconds, and 0.11 seconds with `--optimize`. The same loops over a
`list[list[float64]]`, which call the runtime for each element, took 2.7 and 1.5
seconds. The operators run in compiled loops over whole rows: `(a + b) * row - 1` over
the same shape, a hundred times, took 0.4 seconds, and the same sums written with `get`
and `set` 2.0, or 0.45 and 0.85 with `--optimize`. Memory is the limit there. `matmul` of two matrices with 400 rows and columns takes 0.06 seconds, and
three loops with `get` 0.7. Sorting each row of the 1000 x 1000 matrix takes 0.10 seconds, and copying
each row to a list, `list.sort`, and copying it back 0.36, or 0.24 with `--optimize`. For one vector
with a million elements that is 0.18 against 0.63 or 0.44, and `argsort` takes 0.26. BLAS, SIMD, parallel execution, and GPU
backends are optional future work. An optimized backend must preserve the
specified arithmetic, error, and ownership behavior.

## Alternatives considered

- Nested `list[list[T]]` values are available today but do not guarantee a
  rectangular shape or contiguous numeric storage.
- A two-dimensional-only matrix API has a smaller initial implementation, but
  would force a later incompatible expansion for tensor workloads. This
  proposal defines N-dimensional shape and operation semantics from the start.
- NumPy-style implicit mutable views can reduce copies but introduce aliasing
  that requires an explicit ownership design in Sigil.
- Automatically converting every numeric operand to `float64` is convenient
  but can silently lose integer precision and ignores an explicit element type.

## Byte matrices

> Accepted on 2026-12-31 and implemented in the compiler written in Sigil. The Python reference compiler does not
> have it. [SEP-105](105-matrix-scalar-mapping.md) and
> [SEP-106](106-matrix-axis-statistics-and-histograms.md) are not implemented; their functions take `byte` when
> they are added.

`Matrix[byte]` stores one unsigned byte per element, for images, audio, and large matrices. A
4096 x 4096 RGBA image takes 64 MiB, and 256 MiB as `Matrix[int32]`.

```sigil
import std.numbers.matrix as matrix

fn main() -> Result[None, Error]:
    let image: Matrix[byte] = m![[10, 200], [30, 40]]
    let darker: Matrix[byte] = image - 10        # [[0, 190], [20, 30]]
    print(image.sum())                           # 280, an int64
    let wide = try image.convert[int32]()
    print(wide + wide)                           # [[20, 400], [60, 80]], a Matrix[int32]
    print(darker + 100)                          # stops: 190 + 100 does not fit in byte
    return Ok(None)
```

### Contract

`byte` is a numeric element type like the others. The rules of this proposal apply, except as follows.

- **Construction.** `m![...]`, typed constructors (`matrix.zeros[byte](shape)`), and the conversions
  from collections work when the element type is `byte`. It is never inferred: `matrix.from_list` of a
  `list[byte]` with no expected type still gives a `Matrix[float64]`.
- **Literals.** An integer literal from 0 to 255 takes the type `byte`, as in `let c: byte = 255`. Any
  other is `E0380`. This relies on the same rule for scalars in [SEP-003](003-primitive-types.md).
- **Indexing.** `get` returns a `byte` and `set` takes one.
- **Element-wise.** `+`, `-`, and `*` of two byte matrices give a `Matrix[byte]`. A result below 0 or
  above 255 stops the program, or is an `Err` from `matrix.add`, `subtract`, and `multiply`. `/` gives
  `Matrix[float64]`. `negate` is an error (`E0300`), as `-` is for a `byte`. The float functions need
  `convert`. Comparisons, `where`, `minimum`, `maximum`, `clip`, sorting, and searching keep their rules.
- **Scalars and mixing.** The other operand is a byte matrix, a `byte`, or a literal that fits. Every
  other type needs `convert` (`E0300`), also `int32` and `int8`. A scalar `byte` still widens to `int32`
  in arithmetic without a matrix, so `m + (b + c)` needs `byte(b + c)`.
- **Reductions.** `sum`, `prod`, `cumsum`, and `cumprod` give `int64`, or a `Matrix[int64]`, with checked
  overflow. `min`, `max`, `median` and `quantile` follow the rules of the other integer types,
  as do `mean`, `var`, and `std`. `argmin` and `argmax` give `int64`.
- **`matmul`.** Two byte matrices give a `Matrix[int32]`, added and checked in `int32`. An inner length
  up to 33025 cannot overflow.
- **Conversions.** `convert[byte]()` is checked: a fraction, NaN, or a value outside 0 to 255 is an `Err`
  with the reason `Conversion`. Nothing rounds or saturates:
  `m.round().clip(0.0, 255.0).convert[byte]()` says both. From `byte`, every numeric type is exact.
- **Other modules.** `std.numbers.stats` ([SEP-087](087-statistics.md), [SEP-106](106-matrix-axis-statistics-and-histograms.md))
  accepts byte matrices, and `std.numbers.linalg` ([SEP-089](089-linear-algebra.md)) computes them in
  `float64`. `transform` and `zip` ([SEP-105](105-matrix-scalar-mapping.md)) accept `byte` as an
  element and as a result.
- **Ownership and errors.** As for every matrix. Messages name `byte`:
  `matrix +: integer overflow at [0, 1]: 200 + 100 does not fit in byte`.

### Implementation and performance

The runtime's byte code for lists is an element type, with `uint8_t` kernels in `src/runtime/matrix/`. Storage is one byte per
element, a quarter of `int32` and an eighth of `float64`. Checked loops need not use vector
instructions, so no speed gain is promised. [`tests/benchmarks/byte_matrix/`](../../tests/benchmarks/byte_matrix/README.md)
records the time and peak memory of `+`, `sum`, and `matmul` for `byte` and `int32`. Element-wise `byte` is not
slower than `int32`.

### Validation

Native and AddressSanitizer tests of each operation at 0, 1, 254, and 255, both overflow directions,
broadcasting, empty and rank-zero shapes, every conversion with its first value outside the range,
`E0300` and `E0380` cases, reductions above 255, and `matmul` at inner lengths 33025 and 33026. Compare
results with NumPy computed in a wider type.

### Not included

Saturating or wrapping operations, bit operators on matrices, byte lanes of
[SEP-052](052-simd-vector-types.md), and a change of the `Matrix[int32]` pixels of
[SEP-115](115-still-image-png.md) or the `float64` samples of [SEP-116](116-wav-pcm-audio.md).

### Decisions for review

All recommendations were accepted on 2026-12-31 as the contract above.

| Question | Decision and trade-off | Other choices |
| --- | --- | --- |
| Result of `+ - *`? | `byte`, checked: keeps the memory and the rule of `int8` | widen to `int32` as scalars do (four times the memory); saturate (silent, usual for images) |
| `sum`, `prod`, `cumsum`, `cumprod`? | `int64`: a `byte` total overflows almost at once. Differs from `int8` | stay `byte`; `int32` |
| `matmul` result? | `int32`: matches scalar widening | `int64` (twice the memory, never overflows in practice); `byte` (nearly always overflows) |
| Mixing with other element types? | explicit `convert`, as today | widen to the other type |
| Out of range in `convert[byte]`? | `Err`; `clip` is written by the caller | a saturating conversion |
| `std.numbers.stats` and pixels? | stats accept bytes; `Pixels` stays `Matrix[int32]` | change `Pixels`, which breaks programs |

## References

- [NumPy array objects](https://numpy.org/doc/stable/reference/arrays.html)
- [NumPy routines](https://numpy.org/doc/stable/reference/routines.html)
- [Python Array API specification](https://data-apis.org/array-api/latest/API_specification/)
- [NumPy broadcasting](https://numpy.org/doc/stable/user/basics.broadcasting.html)
- [NumPy copies and views](https://numpy.org/doc/stable/user/basics.copies.html)
- [Python Array API matrix multiplication](https://data-apis.org/array-api/latest/API_specification/generated/array_api.matmul.html)
- [SEP-003 — Primitive Types](003-primitive-types.md)
- [SEP-004 — Operators and Assignment](004-operators.md)
- [SEP-009 — Collections](009-collections.md)
- [SEP-016 — Records](016-records.md)
- [SEP-021 — Generics](021-generics.md)
- [SEP-052 — SIMD and Vector Types](052-simd-vector-types.md)

## Revision history

### Update — 2026-12-23

- Accepted [checked conversions](#conversions-with-sigil-collections) between
  lists, fixed arrays and matrices. Conversions copy elements explicitly.

### Update — 2026-12-25

- Added matrix median and quantile methods alongside the statistical functions
  in [SEP-087](087-statistics.md).

### Update — 2026-12-28

- Linked matrix types to their scalar, collection and generic prerequisites and to
  statistics and linear algebra.

### Update — 2026-12-30

- Linked the accepted complex element type and promotion rules of SEP-095.

### Update — 2026-12-31

- Accepted [byte matrices](#byte-matrices) for images, audio and large matrices: the
  element type `byte` with checked element-wise results, `int64` totals and `int32` products. Not
  implemented. Existing programs do not change.
- Implemented [byte matrices](#byte-matrices) in the compiler written in Sigil, with the guide,
  [`24f-byte-matrices.sl`](../examples/02-intermediate/24f-byte-matrices.sl) and a benchmark. `matmul` of the
  matrix module now has a second type parameter for the result, which the compiler fills in, so calls do not
  change. The Python compiler still rejects `Matrix[byte]` outside the standard modules.
