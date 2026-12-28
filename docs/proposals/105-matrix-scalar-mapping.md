---
sep: 105
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
categories: [numerical-computing, type-system]
depends-on: [046, 059]
related: [021, 095]
---

# Scalar Mapping over Matrices

> **Status:** proposed. Answers [#732](https://git.rdenadai.dev/rdenadai/sigil/issues/732).

## Motivation

[SEP-059](059-numeric-matrices.md) provides named kernels and broadcasting. A
custom elementwise rule still needs a loop over indices, explicit output
allocation and a separate traversal for each rank or shape.

## Proposed interfaces

Three eager methods operate on any `Matrix[T]` with a supported element
type. In the signatures below `U` and `V` are inferred from the callback
and the second matrix. The type of the callback includes its empty effect set.

- `m.map(apply: Callable[T, U] & {}) -> Matrix[U]` visits every value.
- `m.imap(apply: Callable[list[int64], T, U] & {}) -> Matrix[U]` supplies
  the logical coordinates first, then the value. The list has one entry per
  axis, in the same order as `m.shape()`. It is empty for a scalar.
- `m.zip(other: Matrix[V], apply: Callable[T, V, U] & {}) -> Matrix[U]`
  combines corresponding values. Both operands broadcast to the result
  shape. This method always takes a combining function. A pair alone would
  have an unsupported matrix element type.

The names keep the common operation short. A pipeline over iterators still
uses its own lazy adapters. An explicit second matrix distinguishes `zip`
from a callback that inspects indices.

## Complete example

```sigil
fn select_signal(value: float64) -> bool & {}:
    return value >= 0.5

fn diagonal(index: list[int64], value: float64) -> float64 & {}:
    return index.get(0) == index.get(1) ? value : 0.0

fn clip(value: float64, limit: float64) -> float64 & {}:
    return value > limit ? limit : value

fn main():
    let scores = m![[0.0, 0.9], [0.5, 0.1]]
    let limits = m![0.4, 0.6]
    print(scores.map(select_signal))  # [[false, true], [true, false]]
    print(scores.imap(diagonal))      # [[0, 0], [0, 0.1]]
    print(scores.zip(limits, clip))   # [[0, 0.6], [0.4, 0.1]]
```

The example's diagonal callback assumes rank two. Calling it on a vector
hits the usual bounds check. A general callback may inspect the index length.

## Semantics and errors

Check the operand dtypes first. Type each callback argument from its
corresponding input, including mixed dtypes for `zip`. Infer the result
dtype from the return value and check it against the element rules of
SEP-059. There is no automatic narrowing. Diagnose an incompatible argument,
unsupported result or unresolved return type at the callback. Apply
[SEP-046](046-pure-functions.md) to named functions, method values and
lambdas alike. No I/O, suspension or mutation through captures is allowed.

Resolve shapes before invoking any callback. For `zip`, align trailing
axes and expand unit extents as in SEP-059. A known mismatch is a compile
error. A dynamic mismatch stops the program with the operation and both
shapes. A zero extent broadcast against one stays zero.

Allocate independent output storage. Visit logical row-major positions
with the last axis varying fastest, even across strided views. A rank-zero
result calls the function once. Any empty axis gives zero calls. Coordinates
seen by each invocation are independent values. Existing arithmetic traps,
bounds checks and contracts keep their normal meaning. Stop at the first
failing position. Neither operand is modified.

## Decisions and alternatives considered

Use a single pure `map`. A function returning `Result[U, E]` can itself
be pure, but inferring its return type as the element would construct
`Matrix[Result[U, E]]`, which has no storage representation in SEP-059.
The analyzer must diagnose this case and suggest an explicit loop that
propagates the first error with `try`.

Lifting a fully typed callback to `Result[Matrix[U], E]` is technically
possible. It requires a second return rule in the matrix method checker,
inference of both types for partially specified `Ok` and `Err` branches,
and a lowering that releases partial output and transfers an owned error.
This design keeps the same return rule for all three methods. It adds no
`try_map`. Reconsider lifting only with inference tests and an ownership
proof for the early exit.

## Implementation notes and performance

Specialize the traversal in Sigil where possible, using the existing
matrix shape checker and logical strides. A broadcast axis uses a zero
stride. Avoid expanding either operand or materializing coordinate lists
in `map` and `zip`. Inline a known pure callback when order and traps are
preserved. Avoid assuming that a pure callback cannot fail.

For N output elements of rank R, target O(N + R) traversal work plus the
callback cost and O(R) scratch, excluding the output. Exposing every index
can cost O(N × R) copies. Measure that cost separately. Optimize away a
coordinate copy only when its identity and lifetime cannot be observed.

## Validation

Cover shape preservation, scalar inputs, empty axes, reversed views,
mixed dtypes, invalid callbacks, rank-three broadcasting and checked overflow
in both build modes. Compare against explicit typed Sigil loops in
`tests/benchmarks/` for small matrices and million-element arrays. Report
time per element, allocation count, peak memory and binary size for each
method. Include a dtype-changing callback and a non-inlined callback.

## Revision history

### Update — 2026-12-28

- Kept `map` pure and added `imap` and broadcast `zip`. Fallible callbacks still need
  explicit propagation because matrices cannot store Result elements.
- Indexed the proposal under `numerical-computing`, `type-system` and recorded
  prerequisites for implementation planning.
- Used `list.get` for diagonal coordinates because bracket indexing on a
  list fails with E0381. The callback still expects a rank-two matrix.
