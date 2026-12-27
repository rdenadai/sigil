---
sep: 105
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Scalar Mapping over Matrices

> **Status:** proposed. Answers [#732](https://git.rdenadai.dev/rdenadai/sigil/issues/732).

## Motivation

[SEP-059](059-numeric-matrices.md) provides named kernels and broadcasting. A
custom elementwise rule still needs a loop over indices, explicit output
allocation and a separate traversal for each rank or shape.

## Proposed interface

Add one `Matrix` method. For a receiver of type `Matrix[T]`, the candidate is
`values.map[U](apply: Callable[T, U] & {}) -> Matrix[U]`. Infer `U` from the
callable return type, using the receiver's dtype for its argument. Apply the
supported matrix dtype rules to both `T` and `U`. Diagnose unsupported return
types at the callback. There is no implicit narrowing or promotion of the
mapped result beyond normal callback typing.

```sigil
fn select_signal(value: float64) -> bool & {}:
    return value >= 0.5

fn main():
    let scores = m![[0.0, 0.9], [0.5, 0.1]]
    let mask = scores.map(select_signal)
    print(mask)
```

## Semantics

Allocate an independent result with the same rank and shape. Keep the input
unchanged, even when it shares storage with a view. Apply the callback to one
scalar at a time in logical row-major order, with the final axis varying
fastest. A rank-zero matrix invokes it once. If any dimension has size zero,
preserve the shape and invoke it zero times. Where the compiler supports views,
follow their logical indices rather than their underlying storage order.

Use the pure callable contract of [SEP-046](046-pure-functions.md). A callback
cannot mutate the receiver through a capture, perform I/O or suspend. The
ordinary language rules still apply to checked arithmetic, contracts and
failures within the callback. Allocating or indexing storage follows
SEP-059. An implementation may inline within those contracts. Reordering,
parallel callbacks, in-place mapping and fallible callback lifting are
outside the first design.

## Validation

Compile named functions and context-typed lambdas for supported dtype changes,
including float-to-bool. Reject effectful callbacks and invalid dtypes.
Test rank zero, rank greater than two, empty axes, views where available,
preservation of input and checked overflow. Compare throughput, binary size
and peak working memory against an explicit typed Sigil loop in default and
optimized builds. Coordinate dtype expansion with #664 and existing kernel
work with #666.
