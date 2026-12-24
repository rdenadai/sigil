---
sep: 059
status: proposed
proposed: 2026-12-23
approved:
implemented:
superseded-by:
---

# Numeric Arrays and Matrices

> **Status:** proposed. The syntax and APIs in this proposal are not implemented.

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
Vectors, matrices, and higher-rank tensors use the same `Matriz[T]` type.
Scalar-shaped arrays of rank zero can be created with an explicit constructor;
ordinary numeric scalars remain distinct values. Sparse arrays, automatic
differentiation, GPU execution, and machine-learning models are outside v1.
Distance and fuzzy libraries can depend on this foundation in separate
proposals. Scalar implementations of those libraries do not depend on this
proposal.

## Syntax and construction

`Matriz[T]` is a homogeneous N-dimensional numeric array whose elements have
type `T`. The type name covers arrays of any rank, including vectors and
tensors. In this document, "array" means this type unless stated otherwise.
The proposed public name is `Matriz`, matching the requested spelling. It is
case-sensitive. The final module location and whether an English alias is
needed remain open questions.

```sigil
# Explicit element type.
let x: Matriz[int32] = m![[1, 2], [3, 4]]

# Matriz without an element type defaults to Matriz[float64].
let y: Matriz = m![[1, 2], [3, 4]]

# A vector and a tensor with three axes.
let vector = m![1, 2, 3]  # Matriz[float64], shape (3,)
let tensor = m![[[1, 2], [3, 4]], [[5, 6], [7, 8]]]  # shape (2, 2, 2)

# Explicit floating precision.
let z: Matriz[float32] = m![[1.0, 2.0], [3.0, 4.0]]
```

These examples are proposal syntax, not runnable programs. Supported v1
element types are `int8`, `int32`, `int64`, `float32`, and `float64`.
`byte`, `complex`, and other types are future decisions.

`![...]` already denotes an array literal in the current grammar. A matrix
literal instead starts with the contiguous prefix `m![`. The `m` is a
contextual prefix, not a reserved keyword, so a variable named `m` remains
valid. The parser recognizes the prefix only when the identifier `m`, `!`,
and `[` are adjacent in the source. Whitespace or a newline inside the prefix
is not permitted. Existing `![...]` literals retain their array meaning,
including when nested; they do not become matrices based on context. The
prefix is distinct from the proposed macro call syntax `name!(...)` in
[SEP-027](027-macros.md). A variable named `m` is not read by `m![...]`.

An unannotated `m![...]` is a `Matriz[float64]`. When an array
literal appears in a context expecting `Matriz[T]`, including a binding,
argument, return, or field, its elements use `T`. A bare `Matriz` expectation
uses `float64`. If the expected type is not a matrix, ordinary type checking
applies; the literal is not silently converted into an array or list.

```sigil
let m = 7                         # ordinary identifier remains valid
let values = ![[1, 2], [3, 4]]   # existing array literal semantics
let matrix = m![[1, 2], [3, 4]]   # proposed Matriz[float64]
```

A construction API also creates an array from nested values available at runtime.
Its spelling and accepted collection types must be finalized with the module API.

```text
m = matrix.from_nested([[1, 2], [3, 4]])  # proposed Matriz[float64]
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

## API sketch

The following names are candidates for a small `std.matrix` API. They are
illustrative and must be settled before acceptance.

- `matrix.from_nested(values)` creates `Matriz[float64]`, checking
  rectangularity. `matrix.scalar(value)` explicitly creates a rank-zero array.
- `matrix.zeros(shape)` and `matrix.ones(shape)` create `float64` arrays of
  any rank. Typed forms explicitly select `T`.
- `m.shape()` returns an immutable sequence of dimensions and `m.rank()`
  returns their count. The concrete shape sequence type is a design decision.
- `m.get(indices)` and `m.set(indices, value)` use an index for each axis;
  direct indexing syntax is an open question.
- `m.copy()` creates independent storage. `m.reshape(shape)` checks element
  counts and `m.transpose()` reverses axes; an explicit permutation can be
  considered. Both return copies in v1.
- `m.sum()`, `m.min()`, `m.max()`, and `m.mean()` reduce the whole array.
  Explicit axis variants reduce a selected dimension.
- `a.matmul(b)` performs matrix multiplication over the last two axes and
  handles vector inputs as described below. Ordinary `a * b` is element-wise.

Runtime construction, indexing, shape-sensitive operations, and reductions on
empty inputs must have checked `Result`-returning forms. Whether operators use
traps, diagnostics, or another existing convention for dynamic failures is an
open question. An implementation must not silently truncate an operand or
return a partial result after an error.

## Semantics

### Storage and indexing

Elements use contiguous row-major storage in v1, with the final axis varying
fastest. A scalar access supplies exactly one index per axis; rank-zero arrays
use an empty index sequence. Indices start at zero. Negative indices and
out-of-bounds indices are errors. Size and offset
arithmetic are checked before allocation or access. A shape whose element
count or allocation size cannot be represented is an error.

The dimensions are runtime values in v1. The compiler may diagnose a
statically known mismatch, but a successful check does not replace runtime
validation for dynamic shapes. Static shape types are not required by this
proposal.

### Element types and results

`Matriz` means `Matriz[float64]`, not an inference from the first element.
An explicit `Matriz[T]` selects `T` for all elements. Constructors without an
explicit element type also use `float64`. This rule is local to matrices and
does not change `float` as the existing alias for `float32`.

An element-wise operation on two arrays of the same element type preserves that type,
except division and mean as described below. For mixed element types, v1
requires an explicit conversion to a common type. Scalar operands use the
same rule, except a numeric literal can take the array element type when it is
representable. Explicit conversions must state the target type and report or
trap on invalid conversion according to the chosen checked API.

Integer addition, subtraction, multiplication, and integer matrix products
follow Sigil's checked integer overflow rules. Integer `/` produces
`Matriz[float64]`; mean returns `float64` for integer inputs. Conversion of an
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
`Matriz`; conversion requires an explicit constructor.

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
storage. Arithmetic, `reshape()`, and `transpose()` create new arrays in v1. This avoids
implicitly exposing a mutable view.

Indexing and slicing are separate decisions. `get` returns a scalar value;
no slice or partial-index view is introduced in v1. If views are added later, their
aliasing, lifetime, mutation, and interaction with frozen records, effects,
workers, and foreign calls require an explicit contract. Matrices placed in
records or captured by closures must obey the existing ownership and freezing
rules. Native tests must verify these interactions before marking support
implemented.

### Reductions and axes

An axis names the dimension being reduced. In a two-dimensional array, axis
`0` reduces rows and returns shape `(columns,)`; axis `1` reduces columns and
returns shape `(rows,)`. In an N-dimensional array, reducing axis `i` removes
that axis and preserves the order of the other axes. Reducing the sole axis
returns a rank-zero `Matriz`. A reduction without an axis returns a scalar
numeric value. An invalid or negative axis is an error. The representation of
the axis argument and any `keepdims` option remain open.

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
   closures, and allocation
   failures with native and AddressSanitizer tests.
3. Implement element-wise operations, scalar operations, broadcasting, and
   checked integer arithmetic. Compare small reference vectors with NumPy.
4. Add `matmul`, transposition, and reductions with explicit axis and empty
   input rules. Measure realistic workloads and verify optimized builds.
5. Publish runnable examples and user-guide documentation. Add property tests
   for shape, arithmetic, copying, and error invariants. Future `distance` and
   `fuzzy` modules integrate through separate proposals.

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

- Should the public type be `Matriz`, `Matrix`, or should one be an alias?
  This draft uses the requested `Matriz` spelling.
- What is the final construction syntax for typed `zeros`, `ones`,
  `from_nested`, and scalar arrays, and should `Matriz` require an import?
- How should the lexer and parser recognize adjacent `m![` tokens and report
  malformed prefixes while preserving an ordinary identifier named `m`?
- Which error forms should operators and constructors use when shape is only
  known at runtime?
- What shape-sequence and index-sequence types should the API expose, and what
  are the empty-input and NaN policies for every reduction?
- Should `int64` to `float64` conversion check exactness at runtime or require
  explicit user-selected rounding? This draft rejects silent loss.
- Should v1 support axis permutations and `keepdims`, or introduce those in
  a later stage? Broadcasting and N-dimensional shape semantics are in scope.

## References

- [NumPy array objects](https://numpy.org/doc/stable/reference/arrays.html)
- [NumPy broadcasting](https://numpy.org/doc/stable/user/basics.broadcasting.html)
- [NumPy copies and views](https://numpy.org/doc/stable/user/basics.copies.html)
- [Python Array API matrix multiplication](https://data-apis.org/array-api/latest/API_specification/generated/array_api.matmul.html)
- [SEP-003 — Primitive Types](003-primitive-types.md)
- [SEP-004 — Operators and Assignment](004-operators.md)
- [SEP-009 — Collections](009-collections.md)
- [SEP-016 — Records](016-records.md)
- [SEP-052 — SIMD and Vector Types](052-simd-vector-types.md)
