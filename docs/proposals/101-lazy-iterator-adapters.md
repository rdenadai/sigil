---
sep: 101
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Lazy Iterator Adapters

> **Status:** proposed. Answers [#730](https://git.rdenadai.dev/rdenadai/sigil/issues/730).

## Motivation

[SEP-028](028-iterator-values-and-consumption.md) supplies single-pass cursors and
[SEP-029](029-lazy-pipeline-operations.md) supplies their core pipeline stages.
Applications can transform, filter, skip and consume a cursor. Fixed-size
chunks, sliding windows and pairs of sources still need manual pulling and
error propagation.

## Proposed interfaces

Add source-first functions to `std.data.iter`, imported as `it` in the examples.
The signatures below describe the required cursor behavior. During design,
verify which concrete sources can use the same `Iterable` entry point as the
current pipeline, in addition to taking an explicit cursor.

| Candidate interface | Behavior |
| --- | --- |
| `chunk[T](source: Iterator[T], size: int64) -> Iterator[list[T]]` | Pull up to `size` items per chunk, including the final short chunk. |
| `window[T](source: Iterator[T], size: int64, step: int64 = 1) -> Iterator[list[T]]` | Yield only complete windows. An overlap reuses buffered items, and a gap consumes skipped items. |
| `chain[T](first: Iterator[T], second: Iterator[T]) -> Iterator[T]` | Pull the second cursor once the first is exhausted. |
| `zip[T, U](left: Iterator[T], right: Iterator[U]) -> Iterator[tuple[T, U]]` | Pull left, then right, ending when either cursor is exhausted. |
| `take_while[T](source: Iterator[T], predicate: Callable[T, bool]) -> Iterator[T]` | Consume up to and including the first item that fails the predicate. That item is omitted from output. |
| `drop_while[T](source: Iterator[T], predicate: Callable[T, bool]) -> Iterator[T]` | Skip matching items, then yield the first failure and the remainder. |

```sigil
import std.data.iter as it

fn example() -> Result[list[list[int32]], PipelineError]:
    let windows = it.window(iter([10, 20, 30, 40, 50]), 3, step=2)
    return to_list(windows)
```

This returns `Ok([[10, 20, 30], [30, 40, 50]])`. Once the corresponding compiler
path is validated, the pipeline spelling is
`source |> it.window(3, step=2) |> to_list()`.

## Semantics

Constructing an adapter neither pulls a source nor invokes its predicate.
An exhausted cursor stays exhausted. A source failure ends the adapter and
reaches its terminal with the source's `PipelineError` intact. A failed pull
discards any incomplete chunk or window. Require positive sizes and steps. Diagnose nonpositive literals during analysis.
For a nonpositive dynamic value, return an already failed cursor whose first
and later pulls report a typed bad-size or bad-step `PipelineError` without
touching the source, following the error timing of SEP-029.

Public chunks and windows own distinct list storage. The items follow normal
Sigil value and ownership semantics. Internal state stays bounded by the
requested window, independently of source length. For `zip`, a left item can
already have been consumed when a right pull ends or fails. If the left ends,
the right is not pulled again. Aliases share the same cursor, so zipping a
cursor with itself takes two successive items for each pair.

Predicate calls follow source order and run only as part of pulling. Reuse the
pipeline effect and capture rules. Joining all equal keys would need storage
proportional to the input. A later `group_runs` could group consecutive keys
with clear rules for a run that grows indefinitely. Review flattening, bounded
async mapping, and new terminals separately after the first adapters compose
with existing ones.

## Compiler dependency and validation

[Issue #728](https://git.rdenadai.dev/rdenadai/sigil/issues/728) reproduces a
missing reference-backend specialization when a generic stage is imported.
Keep the direct-call spelling usable and exercise both forms before documenting
the imported pipeline spelling as usable across compiler backends. The #466
native audit passed the reduced generic identity case.

Test cursor aliases, input mutation during a pull, early termination,
empty sources, downstream errors and callback order. Measure time and maximum
memory on large and unbounded sources using a bounded consumer.
