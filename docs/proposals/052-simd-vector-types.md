---
sep: 052
status: proposed
proposed: 2026-12-19
approved:
implemented:
superseded-by:
categories: [numerical-computing, type-system]
depends-on: [003, 004]
related: [051, 059]
---

# SIMD and Vector Types

> **Status:** proposed. Design only; nothing is implemented. All syntax on
> this page is proposed. Low priority.

## Motivation

Numeric kernels (dot products, image filters, physics steps, checksums)
apply one operation to many values. CPUs do this with SIMD registers, and
LLVM exposes them as vector types (`<4 x float>`). Sigil programs reach SIMD
today only when LLVM's loop vectorizer does it for them, under `--optimize`
(experimental `-O3`).

The vectorizer handles many simple loops. It gives up on others: loops with
reductions over floats (reordering changes the result, so it needs
permission), loops with Sigil's checked integer overflow on every `+`
([SEP-004](004-operators.md)), and data layouts it cannot prove contiguous.
An explicit vector type lets the program state the parallelism and get the
same instructions on every build.

Because `-O3` already vectorizes many loops, this SEP is low priority. It
exists so the design is ready when a workload needs it.

## Syntax

```sigil
from std.numbers.simd import dot, splat

let a: vector[float32, 4] = ![1.0, 2.0, 3.0, 4.0]
let b: vector[float32, 4] = ![2.0, 3.0, 4.0, 5.0]
let c = a * b                       # ![2.0, 6.0, 12.0, 20.0]
let product = dot(a, b)             # 40.0
let ones: vector[int32, 8] = splat(1)
```

`vector[T, N]` is a type form. `vector` is resolved as a type name in type
positions only; it is not a lexer keyword, so existing identifiers named
`vector` stay valid.

There is no vector literal. `![...]` is the array literal
([SEP-009](009-collections.md)). When the expected type is `vector[T, N]`, an
array literal of length `N` builds a vector, the same way an integer literal
takes a wider or narrower declared type
([SEP-003](003-primitive-types.md)). Without an expected vector type, `![...]`
stays an array.

`vector(array)` and `array(vector)` convert explicitly between equal `T` and
`N`.

## Semantics

### Element types and lengths

- `T` is `byte`, `int8`, `int32`, `int64`, `float32`, `float64`, or `bool`
  (a mask).
- `N` is a compile-time constant, with the rules of array lengths (SEP-009),
  and a power of two from 2 to 64.
- Vectors are values: assignment copies, and there is no aliasing. This
  differs from arrays, which share a handle (SEP-009).

### Operators

Element-wise, between two vectors of the same type and length, or between a
vector and a scalar of `T` (the scalar is splatted):

| Operators | Element types | Result |
|---|---|---|
| `+ - *` | numeric | `vector[T, N]` |
| `/` | float | `vector[T, N]` |
| `// %` | integer and float | `vector[T, N]`, same rounding as scalars |
| `& \| ^ ~ << >>` | integer | `vector[T, N]` |
| `== != < <= > >=` | numeric | `vector[bool, N]` |
| `and or not` | `bool` | `vector[bool, N]` |

Integer overflow keeps the scalar rule: it traps (SEP-004). The check is one
vector overflow intrinsic plus one reduction of its flag vector per
operation. `std.numbers.simd` provides `wrapping_add`, `wrapping_sub`, and
`wrapping_mul` for kernels that want modular arithmetic. Division by zero in
any lane traps.

Indexing reads and writes lanes: `v.get(i)`, `v.set(i, x)` on a mutable
binding. An invalid index traps.

`if v == w:` is rejected: a comparison yields a mask, not a `bool`. Use
`all_lanes(mask)` or `any_lane(mask)` from `std.numbers.simd`. (`all` and `any`
are junction keywords, [SEP-019](019-junctions.md), so the names differ.)

### `std.numbers.simd`

| Function | Meaning |
|---|---|
| `splat[T, N](x)` | every lane is `x`; `N` from the expected type |
| `dot(a, b)` | sum of `a * b` |
| `reduce_sum(v)`, `reduce_min(v)`, `reduce_max(v)` | horizontal reductions |
| `shuffle(v, indices)` | lanes reordered by a constant index array |
| `select(mask, a, b)` | lane-wise `mask ? a : b` |
| `all_lanes(mask)`, `any_lane(mask)` | mask reductions |
| `load(array, offset)`, `store(array, offset, v)` | contiguous array access; bounds checked |

These are natives of the module ([SEP-042](042-standard-library-modules.md)).
They need type parameters, like the `std.concurrent.worker` natives that SEP-045
admitted; this SEP asks for the same amendment.

### Floating-point reductions

Float addition is not associative, so a reduction's result depends on its
order. `reduce_sum` and `dot` are defined as a **sequential, in-order** sum
from lane 0 to lane `N - 1`. LLVM's ordered reduction intrinsic gives that
result on every target. This is slower than a tree reduction.

`std.numbers.simd.reduce_sum_fast` and `dot_fast` permit any association order
(LLVM's `reassoc` flag). Their result may differ between targets and
optimization levels, and the documentation says so.

Lane-wise float operations follow IEEE 754 per lane, as scalar operations do.
NaN propagates per lane. `reduce_min` and `reduce_max` follow scalar `min`
and `max` (`llvm.minnum`, `llvm.maxnum`, [SEP-008](008-builtins.md)).

### Lowering

`vector[T, N]` lowers to the LLVM vector type `<N x T>`. LLVM legalizes
vectors wider than the target's registers into several registers, and lowers
unsupported operations to scalar code. Programs therefore compile on every
target; SIMD speedups are not guaranteed on every target.

Alignment is the natural alignment of `<N x T>`. In records, tuples,
collections, and unions, vectors are stored like other fixed-size values.

### Effects, contracts, verification

Vector operations are pure (SEP-046). Contracts may mention vectors. In the
optional verified fragment ([SEP-055](055-static-verification.md)), integer
vectors are in scope (bit-vector lanes); float vectors are outside v1, as
floats are.

## Dependencies

- [SEP-009](009-collections.md): array literals and compile-time lengths.
- [SEP-003](003-primitive-types.md) and [SEP-004](004-operators.md): element
  types and operator semantics per lane.
- [SEP-042](042-standard-library-modules.md): `std.numbers.simd` natives, with the
  type-parameter amendment from [SEP-045](045-workers-and-isolates.md).

Optional: [SEP-051](051-compile-time-execution.md) for computed lane counts
and shuffle masks; [SEP-055](055-static-verification.md) for integer vectors.

## Phasing

1. **MVP:** `vector[T, N]` for `int32`, `int64`, `float32`, `float64`;
   literal adoption; arithmetic and comparison operators; `splat`, `dot`,
   `reduce_sum`, `select`, `all_lanes`, `any_lane`, `load`, `store`.
2. `shuffle`, masks in records and collections, `byte` and `int8` lanes.
3. Wrapping arithmetic and fast reductions.

## Alternatives considered

- **Rely on auto-vectorization only.** Today's state. Kept as the default
  for ordinary loops; this SEP adds a tool, it does not replace that.
- **A distinct vector literal** (for example `<1.0, 2.0>`). Rejected: it adds
  syntax, and `<` conflicts with comparison. Expected-type adoption of `![...]`
  matches how literals already work.
- **Make `array[T, N]` vectorized.** Rejected: arrays are shared handles with
  mutation, lists of methods, and arbitrary lengths; changing their layout
  would break their semantics.
- **Tree-order reductions by default.** Rejected: results would differ from
  the obvious sequential sum, and between targets.

## Open questions

- Should `print` show vectors as `![...]` or `vector![...]`?

Kept as the semantics above say, until a measurement asks for a change:

- Lengths are powers of two from 2 to 64.
- Vector arithmetic checks for overflow, with explicit wrapping helpers.
- A scalar beside a vector is repeated without an explicit `splat`.

## Status

Proposed. No compiler stage implements vector types.

## See also

- [Collections](009-collections.md)
- [Operators](004-operators.md)
- [Standard Library Modules](042-standard-library-modules.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Classified the SIMD proposal under numerical computing and the type system. Linked
  existing matrix operations.

### Update — 2026-12-30

- Kept the lengths, the overflow check, and the implicit scalar. Printing stays open.
