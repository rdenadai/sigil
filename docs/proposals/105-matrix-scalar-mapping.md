---
sep: 105
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [numerical-computing, type-system]
depends-on: [029, 046, 059, 095]
related: [018, 021]
---

# Transforming Iterators and Matrices

> **Status:** accepted on 2026-12-29. Implementation tracked in [#732](https://git.rdenadai.dev/rdenadai/sigil/issues/732).

## Motivation

[SEP-059](059-numeric-matrices.md) provides named kernels and broadcasting. A
custom elementwise rule still needs a loop over indices, explicit output
allocation and a separate traversal for each rank or shape.

## Interfaces

Extend the existing `transform` builtin from [SEP-029](029-lazy-pipeline-operations.md)
and add `itransform` alongside the proposed `zip` builtin. The first argument determines the execution
model at compile time. No import or matrix method is required.

| Direct call | Pipeline | Callback arguments |
| --- | --- | --- |
| `transform(xs, f)` | `xs \|> transform(f)` | value |
| `itransform(xs, f)` | `xs \|> itransform(f)` | index, value |
| `zip(xs, ys)` | `xs \|> zip(ys)` | none, iterator sources only |
| `zip(xs, ys, f)` | `xs \|> zip(ys, f)` | left value, right value |

Infer the input types T and V from the sources and U from the callback.
Use the same inference for named functions and lambdas in either spelling.
Only iterator sources support pairing without a callback. For two
matrices, reject `zip(xs, ys)` and suggest `zip(xs, ys, f)` because
`Matrix[tuple[T, V]]` has no supported storage representation.
Keep `map[K, V]` for dictionaries. Introduce no `map` or `imap` aliases.

### Iterator sources

For every concrete source supported by SEP-029 and for `Iterator[T]`,
the callback forms return a lazy `Iterator[U]`. A concrete source creates
a fresh cursor per argument. An existing cursor shares its position with
its aliases. Apply SEP-029 callback and effect rules to all three stages,
including its treatment of a returned Result as ordinary data.

- `transform` keeps its existing behavior.
- `itransform` passes a zero-based `int64` position in the input to this
  stage. After filtering, count only accepted items. After emitting
  `INT64_MAX`, pull once on the next request. Propagate exhaustion or a
  source error normally. An extra item is consumed and raises the sticky
  `PipelineError` with code `index_overflow` specified for SEP-101
  enumeration. Do not call the callback for that item.
- `zip(xs, ys)` yields `Iterator[tuple[T, V]]`. Both forms follow the
  [SEP-029 pull rules](029-lazy-pipeline-operations.md#proposed-builtin-extension),
  including left-first consumption and stopping at the shorter source.

Creation and `take(0)` pull nothing. Each adapter needs constant extra
space. Consumers observe failures through SEP-029 terminals or `next`.

### Matrix sources

For `Matrix[T]` each valid call eagerly produces a new `Matrix[U]`.
The unary operations preserve shape and rank. The callback signatures are

- `transform` takes `Callable[T, U] & {}`.
- `itransform` takes `Callable[list[int64], T, U] & {}`. Its first
  argument holds zero-based logical coordinates in shape order, including
  an empty list for rank zero.
- `zip` takes a second `Matrix[V]` and `Callable[T, V, U] & {}`.
  Broadcast both inputs under SEP-059. Reject a matrix paired with an
  iterator or concrete collection in either order at analysis time.

An eager stage finishes before the next stage starts, even in a pipeline.
Never flatten a matrix implicitly or change evaluation based on the
expected return type.

## Examples

### Lazy positions

```sigil
fn add_position(index: int64, value: int64) -> int64 & {}:
    return index + value

fn main() -> Result[None, PipelineError]:
    let values: list[int64] = [10, 20, 30]
    let cursor = values |> itransform(add_position) |> take(2)
    print(try to_list(cursor))  # [10, 21]
    return Ok(None)
```

### Matrix coordinates and broadcasting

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
    print(transform(scores, select_signal))  # [[false, true], [true, false]]
    print(scores |> itransform(diagonal))  # [[0, 0], [0, 0.1]]
    print(zip(scores, limits, clip))   # [[0, 0.6], [0.4, 0.1]]
```

The example's diagonal callback assumes rank two. Calling it on a vector
hits the usual bounds check. A general callback may inspect the index length.

### Complex elements

[SEP-095](095-complex-numbers-as-elements.md) applies to all three
builtins. Pass each complex value intact, with both float64 components.
Coordinates remain integers. Each argument keeps its source dtype.
For example, a complex matrix and a real matrix can broadcast with a
`(complex, float64)` callback. Arithmetic inside the callback follows
SEP-095. No input is implicitly projected to its real part or magnitude.

```sigil
fn magnitude(z: complex) -> float64 & {}:
    return abs(z)

fn has_imaginary_part(z: complex) -> bool & {}:
    return z.imag() != 0.0

fn scale(z: complex, gain: float64) -> complex & {}:
    return z * gain

fn main():
    let waves: Matrix[complex] = m![[3 + 4i], [2]]
    let gains = m![1.0, 2.0]
    let lengths: Matrix[float64] = transform(waves, magnitude)
    let mask: Matrix[bool] = waves |> transform(has_imaginary_part)
    let scaled: Matrix[complex] = waves |> zip(gains, scale)
    print(lengths)  # [[5], [2]]
    print(mask)     # [[true], [false]]
    print(scaled)   # shape [2, 2], first row 3+4i and 6+8i
```

A real callback can also return `complex` explicitly. Reject ordering
complex values and passing a complex element to a real parameter.
Use an explicit projection such as `z.real()` or `abs(z)` where intended.

## Matrix semantics and errors

Check the operand dtypes first. Type each callback argument from its
corresponding input, including mixed dtypes for `zip`. Infer the result
dtype from the return value and check it against the element rules of
SEP-059 and SEP-095. There is no automatic narrowing. Diagnose an incompatible argument,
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

Matrix callbacks must be pure. A function returning `Result[U, E]` can itself
be pure, but inferring its return type as the element would construct
`Matrix[Result[U, E]]`, which has no storage representation in SEP-059.
The analyzer must diagnose this case and suggest an explicit loop that
propagates the first error with `try`.

Lifting a fully typed callback to `Result[Matrix[U], E]` is technically
possible. It requires a second return rule in the matrix type checker,
inference of both types for partially specified `Ok` and `Err` branches,
and a lowering that releases partial output and transfers an owned error.
This design keeps the same return rule for all three matrix overloads. It adds no
`try_map`. Reconsider lifting only with inference tests and an ownership
proof for the early exit.

## Implementation notes and performance

Specialize the traversal in Sigil where possible, using the existing
matrix shape checker and logical strides. A broadcast axis uses a zero
stride. Avoid expanding either operand or materializing coordinate lists
in `transform` and matrix `zip`. Inline a known pure callback when order and traps are
preserved. Avoid assuming that a pure callback cannot fail.

For N output elements of rank R, target O(N + R) traversal work plus the
callback cost and O(R) scratch, excluding the output. Exposing every index
can cost O(N × R) copies. Measure that cost separately. Optimize away a
coordinate copy only when its identity and lifetime cannot be observed.

## Validation

Compare direct and piped calls for lists, arrays, iterators and matrices.
Test zero pulls, filtered indices, index overflow, short and aliased
sources, errors on either side and early release. Test both lazy `zip` forms. Reject matrix
pairing without a callback and mixed source families. Verify complex outputs, real
magnitudes, boolean masks and mixed broadcasting. Exercise complex
`itransform` on a reversed view and reject implicit component loss.

Cover shape preservation, scalar inputs, empty axes, reversed views,
mixed dtypes, invalid callbacks, rank-three broadcasting and checked overflow
in both build modes. Compare against explicit typed Sigil loops in
`tests/benchmarks/` for small matrices and million-element arrays. Report
time per element, allocation count, peak memory and binary size for each
builtin. Include a dtype-changing callback and a non-inlined callback.

## Revision history

### Update — 2026-12-28

- Kept `map` pure and added `imap` and broadcast `zip`. Fallible callbacks still need
  explicit propagation because matrices cannot store Result elements.
- Indexed the proposal under `numerical-computing`, `type-system` and recorded
  prerequisites for implementation planning.
- Used `list.get` for diagonal coordinates because bracket indexing on a
  list fails with E0381. The callback still expects a rank-two matrix.

### Update — 2026-12-29

- Replaced the proposed matrix methods with source-first builtins so
  iterator and matrix calls share the pipeline syntax of SEP-029.
- Specified complex arguments and result inference under SEP-095 to
  preserve both components unless the callback explicitly projects them.
- Aligned `zip` with SEP-029. Only lazy sources can omit the callback
  because matrices cannot store pairs.
- Accepted the mapping APIs. Existing iterator transforms retain their behavior.
