---
sep: 059
status: accepted
proposed: 2026-12-23
approved: 2026-12-23
implemented:
superseded-by:
---

# Numeric Arrays and Matrices

> **Status:** accepted. The syntax and APIs in this proposal are not implemented.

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
collections and types. It is case-sensitive. The final module location and
import mechanics remain open questions.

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

These examples are proposal syntax, not runnable programs. Supported v1
numeric element types are `int8`, `int32`, `int64`, `float32`, and `float64`.
`bool` is supported for boolean masks with logical operations, not numeric
arithmetic. `byte`, `complex`, and other types are future decisions.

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
let values = ![[1, 2], [3, 4]]   # existing array literal semantics
let matrix = m![[1, 2], [3, 4]]   # proposed Matrix[float64]
```

A construction API also creates an array from nested values available at runtime.
Its spelling and accepted collection types must be finalized with the module API.

```text
m = matrix.from_nested([[1, 2], [3, 4]])  # proposed Matrix[float64]
```

Nested literals must be rectangular at every depth. Siblings have the same
shape and all leaves occur at the same depth. A known ragged or mixed-depth
literal is a compile-time error. Construction from runtime data returns a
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

## API proposal

This section proposes a broad, consistent vocabulary informed by NumPy and
the Array API standard. Names and syntax are subject to review. The groups
identify the intended complete scope, not an assertion that every function is
already implemented or must land in a single change. Functions with domain,
shape, index, allocation, or conversion failures need checked forms as
specified below.

`Matrix` and constructors without an explicit type use `float64`. An
operation on an existing typed array follows its element-type rules; a
`*_like` constructor preserves the source element type and shape unless the
caller explicitly specifies a different type. This is not an implicit
promotion of all existing matrices to `float64`.

### Creation

- `matrix.from_nested(values)` validates and copies rectangular nested data,
  returning `Result[Matrix, MatrixError]`. `matrix.from_rows(rows)` is a
  two-dimensional convenience form with the same checked contract.
- `matrix.scalar(value)` creates an explicit rank-zero array.
- `matrix.zeros(shape)`, `matrix.ones(shape)`, and `matrix.full(shape, value)`
  create arrays of the requested shape.
- `matrix.zeros_like(m)`, `matrix.ones_like(m)`, and
  `matrix.full_like(m, value)` use the shape and element type of `m`.
- `matrix.arange(start, stop, step)` creates a one-dimensional half-open
  sequence. `step` is nonzero and its sign must agree with the desired order.
- `matrix.linspace(start, stop, count)` creates `count` evenly spaced values,
  including both endpoints when `count > 1`. With `count == 1` it contains
  `start`; with `count == 0` it is empty. Negative counts are errors.
- `matrix.eye(rows, columns)` creates a two-dimensional identity-shaped array.
  `matrix.diag(values)` creates a diagonal matrix from a vector.
- `matrix.meshgrid(vectors)` constructs coordinate grids; its indexing order
  and output allocation must be explicit.

Typed constructors explicitly select the element type. The precise generic
call syntax and defaults for `eye` and `arange` are open. No uninitialized
`empty` constructor is exposed in v1. Floating-point `arange` must document its
rounding and length behavior; use `linspace` when an exact count matters.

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
- `m.copy()` returns independent storage. `m.convert[T](policy)` explicitly
  converts element type and returns an error on values the selected policy
  cannot represent.

The shape/index sequence types, exact generic syntax, conversion policies,
and whether direct `m[i, j]` syntax is introduced are open decisions. Default
conversions cannot silently lose precision. Access failures must be visible.

### Conversions with Sigil collections

This amendment was accepted on 2026-12-23. These operations are not implemented
in the current compiler. `list[T]`, fixed-length `array[T, N]`, and `Matrix[T]`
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
  Exact call syntax and how the target supplies `N` are open. Nested fixed
  arrays require each dimension in the target type to be known and checked.

The current [SEP-009](009-collections.md) specifies no conversion from a
runtime iterable to `array[T, N]`. A checked `to_array()` therefore requires
compiler support and an amendment to that rule, not just a library function.
The amendment does not permit runtime values as array type lengths or change
existing `![...]` literal behavior. An implementation must provide the
compiler support and native tests before advertising this conversion.

A nested list cannot encode dimensions after its first empty dimension. For
example, both shapes `(0, 3)` and `(0, 5)` produce empty outer rows. `to_rows`
can return an empty list, but reconstructing the same shape requires the shape
separately. `from_flat` with explicit shape provides the unambiguous round trip.
Rank-zero arrays do not become rank-one lists implicitly; use the scalar
accessor or explicitly flatten when that is intended.

Illustrative pseudocode, subject to final call and generic syntax:

```text
source: list[int32] = [1, 2, 3]
vector: Matrix[int32] = try matrix.from_list(source)
copy: list[int32] = try vector.to_list()
fixed: array[int32, 3] = try vector.to_array()
flat: list[int32] = try vector.to_flat_list()
restored: Matrix[int32] = try matrix.from_flat(flat, vector.shape())
```

Tests must cover both directions for lists and fixed arrays, element types,
empty inputs, rank and fixed-length mismatches, ragged rows, size overflow,
precision-loss rejection, shapes with zero axes, and independent storage after
mutation. Test rank-zero and higher-rank `from_flat` round trips. Confirm that
ordinary list and array behavior stays unchanged. Integrate these checks into
implementation stages 1 and 2 before marking the amendment as implemented. The remaining call syntax and
error type names are implementation decisions; they do not weaken these
accepted success and failure conditions.

### Shape and arrangement

- `m.reshape(shape)` returns a copy with the same elements and a new shape.
- `m.transpose()` returns a copy with axes reversed; `m.permute_axes(axes)`
  returns a copy with an explicitly specified axis permutation.
- `matrix.concatenate(arrays, axis)` joins along an existing axis, while
  `matrix.stack(arrays, axis)` creates a new axis.
- `m.squeeze(axis)` removes an explicitly selected axis of length one;
  `m.expand_dims(axis)` inserts a new axis of length one.
- `m.flatten()` returns a rank-one copy in row-major order.
- `m.flip(axis)` returns a copy with the selected axis reversed.
- `m.broadcast_to(shape)` returns an independent array with values expanded
  under the broadcasting rules; it fails for an incompatible target shape.
- `m.repeat(count, axis)` and `matrix.tile(m, repetitions)` repeat data with
  explicit parameters and checked output sizes.

Shape products, permutations, axis bounds, and allocations are validated.
Except for explicit `set`, these operations return independent storage in v1.
This may use more memory than NumPy views; the ownership is predictable.
Advanced slicing and mutable views remain separate decisions.

### Element-wise arithmetic and mathematics

- `+`, `-`, `*`, and `/` apply element by element, as do their named checked
  counterparts. `m.negate()` and `m.abs()` operate element-wise.
- `matrix.minimum(a, b)`, `matrix.maximum(a, b)`, and
  `m.clip(lower, upper)` select or bound values element by element.
- `m.sqrt()`, `m.exp()`, `m.expm1()`, `m.log()`, `m.log1p()`, `m.log2()`,
  and `m.log10()` provide common numerical functions; `m.pow(exponent)` is an
  element-wise power.
- `m.sin()`, `m.cos()`, `m.tan()`, `m.asin()`, `m.acos()`, and `m.atan()`
  operate in radians. Evaluate `atan2` with two broadcast-compatible inputs.
- `m.floor()`, `m.ceil()`, `m.trunc()`, and `m.round()` apply documented
  rounding semantics. Coordinate scalar numeric conversions with #216.

Element-wise binary operations use the broadcasting and element-type rules
below. Integer overflow follows Sigil's checked semantics. Floating-point
operations follow documented scalar behavior; domains and NaN handling must
be specified for each function before acceptance. In particular, this list
does not silently define a real-valued square root of a negative number.

### Comparisons, masks, and selection

- `matrix.equal`, `not_equal`, `less`, `less_equal`, `greater`, and
  `greater_equal` compare broadcast-compatible arrays element by element.
- Comparisons return `Matrix[bool]`, using the same shaped array type. Boolean
  `and`, `or`, `not`, and reductions `all()` and `any()` operate on these
  masks. The syntax for boolean operations is a design decision.
- `matrix.where(mask, when_true, when_false)` selects between explicitly
  supplied values using broadcasting. Both value operands follow the element
  type rules below.
- `matrix.is_nan(m)`, `is_finite(m)`, and `is_infinite(m)` return boolean
  matrices for supported floating-point arrays.
- `matrix.array_equal(a, b)` compares shape and values exactly;
  `matrix.isclose(a, b, rtol, atol)` returns a mask and
  `matrix.allclose(a, b, rtol, atol)` reduces that comparison to a boolean.
  Tolerance and broadcasting semantics are explicitly documented.

`Matrix[bool]` uses the same storage, ownership, shape, and broadcasting
contracts. Numeric arithmetic on booleans is not defined. Exact equality and
`allclose` need explicit NaN, infinity, signed-zero and empty-shape policies.
Mask-based indexing is not part of v1; `where` constructs a new result.

### Reductions and cumulative operations

- `m.sum(axis)`, `prod(axis)`, `min(axis)`, `max(axis)`, and `mean(axis)`
  reduce all elements when `axis` is omitted or the specified axis otherwise.
  Axis reductions keep that axis with size `1` and return a `Matrix`.
- `m.argmin(axis)` and `m.argmax(axis)` return indices of extrema with a
  documented tie rule and index type.
- `m.cumsum(axis)` and `m.cumprod(axis)` return arrays of the same shape.
- `m.var(axis, ddof)` and `m.std(axis, ddof)` provide variance and standard
  deviation, coordinated with the statistics design in #372.

Shape and axis rules are defined below. Each operation needs explicit empty,
NaN, accumulation, overflow, and insufficient-sample behavior. `ddof` is an
explicit degrees-of-freedom adjustment; its default must be documented.

### Searching and ordering

- `m.sort(axis)` returns a sorted copy; `m.argsort(axis)` returns indices for
  the chosen axis. Stability, NaN ordering, and index type need a decision.
- `m.unique()` returns distinct values in a documented order.
- `m.nonzero()` returns coordinates of nonzero elements in a documented shape.
- `m.searchsorted(values)` finds insertion positions in a sorted rank-one
  array; ordering, tie behavior and preconditions must be explicit.

No operation mutates its input unless its name and contract explicitly say so.
Avoid implementing duplicate generic collection algorithms where the existing
iterator and collection APIs suffice; coordinate with #346.

### Linear algebra

- `a.matmul(b)` is matrix multiplication over the last axes, with batched and
  vector rules below. `matrix.dot(a, b)` may be supplied only with a precisely
  documented contract that is not ambiguous with element-wise multiplication.
- `matrix.outer(a, b)` constructs an outer product of rank-one arrays. A
  cross product can be evaluated separately with explicit dimension rules.
- `m.trace()` sums the diagonal of a two-dimensional matrix. Generalized
  batched trace requires an explicit axis contract.
- `m.diagonal()` returns a copy of a diagonal; its axis and offset parameters
  need a decision.
- `linalg.norm(m, ...)` computes a norm with explicit norm and axis semantics.
- `linalg.solve(a, b)`, `linalg.lstsq(a, b)`, determinant and decompositions
  are covered by #373. Their API may use `Matrix`, but numerical algorithms,
  rank-deficiency handling, backend selection, and delivery are scoped there.

### Numeric pipeline example

The following is illustrative pseudocode. It is not runnable Sigil yet.

```text
samples = m![[1.0, 2.0], [3.0, 4.0]]
weights = m![0.5, 1.0]
scaled = samples * weights       # shape (2, 2), broadcasts along rows
scores = samples.matmul(weights) # shape (2,)
average = scores.mean()          # scalar
mask = matrix.greater(samples, 2.0)
filtered = matrix.where(mask, samples, 0.0)  # new array, shape (2, 2)

left = m![[[1, 2], [3, 4]], [[2, 0], [0, 2]]]
right = m![[1], [1]]
products = left.matmul(right)   # shape (2, 2, 1)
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
program. For example, a proposed `matrix.add(a, b)` returns a `Result`, while
`a + b` stops the program on a shape mismatch. The final checked-function names
and error type are open. Other checked forms cover indexing, conversion, and
invalid reductions. No failure may silently
truncate an operand or return a partial result.

Operations producing a new array own independent storage in v1; only
explicitly mutating operations such as `set` change an existing value.

## Semantics

### Storage and indexing

Elements use contiguous row-major storage in v1, with the final axis varying
fastest. A scalar access supplies exactly one index per axis; rank-zero arrays
use an empty index sequence. Indices start at zero. Negative indices and
out-of-bounds indices are errors. Size and offset arithmetic are checked
before allocation or access. A shape whose element count or allocation size cannot be represented is an error.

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
Floating-point reductions must document the accumulation type and order.
Optimizations may not silently enable reassociation or fast-math.

For sum, the proposed initial accumulator is the array element type and
integer overflow is checked. For mean, `float32` and `float64` inputs use
their respective element type. Minimum and maximum need an explicit policy
for NaN. The final reduction signatures and treatment of empty arrays are
open questions before acceptance.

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

Broadcasting must not copy expanded operands merely to repeat them. The
result still requires storage unless the language later offers an explicit
output operation. Ordinary lists and arrays are not implicitly converted into
`Matrix`; conversion requires an explicit constructor.

### Matrix multiplication

`matmul` follows the shape rules below. Rank-zero operands are errors.

- `(k,)` with `(k,)` returns a scalar numeric value of the result element type.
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

### Ownership and mutation

An array has a fixed shape and owns its contiguous element storage. Passing
or assigning the value follows Sigil's ordinary managed collection rules.
Aliases observe mutation of the same array. `copy()` creates independent
storage. Arithmetic, `reshape()`, and `transpose()` create new arrays in v1.
This avoids implicitly exposing a mutable view.

Indexing and slicing are separate decisions. `get` returns a scalar value;
no implicit slice or partial-index view is introduced in v1. If views are added
later, their aliasing, lifetime, mutation, and interaction with frozen records,
effects, workers, and foreign calls require an explicit contract. Matrices placed in
records or captured by closures must obey the existing ownership and freezing
rules. Native tests must verify these interactions before marking support
implemented.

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
without an axis they return a scalar index. The concrete index type remains
an open decision.

## Errors and diagnostics

The final design must distinguish at least incompatible shapes, ragged input,
out-of-bounds indices, invalid dimensions, size overflow, allocation failure,
invalid numeric conversion, and undefined reductions. Diagnostic codes and
whether checked operations return a shared or matrix-specific error type remain
open. No error path may expose uninitialized elements or leak partially
constructed storage.

## Implementation stages

Each stage has tests and can be reviewed independently.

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
collections on fixed workloads. BLAS, SIMD, parallel execution, and GPU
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

## Open questions

- What is the final construction syntax for typed `zeros`, `ones`,
  `from_nested`, collection conversions, and scalar arrays? Should `Matrix`
  require an import, and how does the target array type supply its static `N`?
- How should the lexer and parser recognize adjacent `m![` tokens and report
  malformed prefixes while preserving an ordinary identifier named `m`?
- What are the final names and error types for the checked functional forms
  of operators and constructors? Operators stop on dynamic shape errors.
- What shape-sequence and index-sequence types should the API expose, and what
  are the empty-input and NaN policies for every reduction?
- Should `int64` to `float64` conversion check exactness at runtime or require
  explicit user-selected rounding? This draft rejects silent loss.
- Which API groups should be included in the first implementation stage?
  Broadcasting and N-dimensional shape semantics are in scope, while the
  candidate function groups can land in separately reviewed stages.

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
