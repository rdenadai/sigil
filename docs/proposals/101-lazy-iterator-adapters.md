---
sep: 101
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [collections, errors]
depends-on: [028, 029, 058]
related: [018, 041]
---

# Lazy Iterator Adapters

> **Status:** accepted on 2026-12-29. Implementation tracked in [#730](https://git.rdenadai.dev/rdenadai/sigil/issues/730).

## Motivation

[SEP-028](028-iterator-values-and-consumption.md) supplies single-pass cursors and
[SEP-029](029-lazy-pipeline-operations.md) supplies their core pipeline stages.
Applications can transform, filter, skip and consume a cursor. Fixed-size
chunks and sliding windows still need manual pulling and
error propagation.

## Interfaces

Add source-first functions to `std.data.iter`, imported as `it` in the examples.
Use an explicit cursor for a stream and the existing `iter` conversion for a collection.

| Candidate interface | Behavior |
| --- | --- |
| `chunk[T](source: Iterator[T], size: int64) -> Iterator[list[T]]` | Pull up to `size` items per chunk, including the final short chunk. |
| `window[T](source: Iterator[T], size: int64, step: int64 = 1) -> Iterator[list[T]]` | Yield only complete windows. An overlap reuses buffered items, and a gap consumes skipped items. |
| `chain[T](first: Iterator[T], second: Iterator[T]) -> Iterator[T]` | Pull the second cursor once the first is exhausted. |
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
requested window, independently of source length.

Pairing sources uses the proposed [SEP-029 builtin extension](https://git.rdenadai.dev/rdenadai/sigil/pulls/750).
Use `zip(xs, ys)` for pairs or `xs |> zip(ys, combine)` to combine items.
Both accept collections and cursors directly. This module exports no
`it.zip` alias. The other adapters can ship independently of the builtin.

Predicate calls follow source order and run only as part of pulling. Reuse the
pipeline effect and capture rules. A bounded pipeline using `take` followed by
`to_list` must stop pulling as soon as it has enough items.

## Five additional interfaces

- `flatten[T](source: Iterator[list[T]]) -> Iterator[T]` removes exactly one
  list layer. Skip empty lists. Pull from the current inner cursor until it
  ends before asking the outer source for another list. Do not recursively
  expand strings or nested values.
- `enumerate[T](source: Iterator[T], start: int64 = 0) -> Iterator[tuple[int64, T]]`
  pairs each item with its successive index. A negative start is valid.
  After emitting the largest index, check whether another item actually
  exists before reporting overflow. This last item has been consumed.
- `distinct[T: Hashable](source: Iterator[T]) -> Iterator[T]` yields the
  first occurrence of each key in source order. Follow the equality and
  hash rules of a Sigil set, including the restrictions on key types.
- `cycle[T](source: Iterator[T]) -> Iterator[T]` yields the first pass
  immediately while caching only items it pulls. After successful exhaustion
  replay them forever. An empty input ends immediately. A failed first pass
  never enters replay.
- `repeat[T](value: T, count: Option[int64] = None) -> Iterator[T]` yields
  the same value indefinitely or exactly the specified number of times.
  The value is evaluated once. Zero yields an empty cursor. Omit the count
  for an unbounded source. As usual, shared values keep their identity.

## Complete example

```sigil
import std.data.iter as it

fn main() -> Result[None, PipelineError]:
    let rows = [[4, 4], [7, 4], [9]]
    let keys = iter(rows) |> it.flatten() |> it.distinct()
    let first = it.cycle(keys) |> take(5) |> to_list()
    print(try first)
    print(try to_list(it.enumerate(iter(['a', 'b']), start=1)))
    print(try to_list(take(it.repeat(42), 3)))
    return Ok(None)
```

The three outputs contain `[4, 7, 9, 4, 7]`, the pairs `(1, 'a')` and
`(2, 'b')`, then `[42, 42, 42]`. The first terminal observes the end of
`keys` once. It never restarts the cursor.

## Error handling

Extend `PipelineError.code` with `invalid_size`, `invalid_step`,
`invalid_count` and `index_overflow` for the respective cases. A negative
literal count is rejected at analysis. A negative runtime count produces a
failed cursor just like a bad window size. Preserve a source error, including
`source_mutated` in an active inner list, without changing its message.
Dropping the last alias releases buffered elements, pending predicates and
all retained cursors, including on early return.

## Implementation notes and cost

Implement state transitions in Sigil wherever the cursor protocol allows.
Reuse the current pipeline failure channel and shared cursor lifetime.
The analyzer forbids application code from constructing `PipelineError`
directly. Route the new codes through the same trusted producer as the
existing pipeline stages. Extend [SEP-018](018-result-and-try.md) and
test sticky failures through every alias before shipping the new codes. Keep direct and piped calls on the same specialization
path. The imported-stage bug in [#728](https://git.rdenadai.dev/rdenadai/sigil/issues/728)
was fixed by [#753](https://git.rdenadai.dev/rdenadai/sigil/pulls/753).
Use that regression as the minimum check for both compilers.

| Operation | Work | Additional retained state |
| --- | --- | --- |
| Chunk and window | Linear in pulls plus copied output elements | At most one working chunk or window |
| Chain, predicates, enumerate and repeat | Constant per pull plus predicate cost | Constant |
| Flatten | Linear in lists visited and items pulled | One current list and its cursor |
| Distinct | Expected constant per key plus hashing and equality | One entry per distinct key |
| Cycle | Constant amortized per item | All items in the first pass |

An infinite source can make `cycle` retain unbounded data. Prefer
`cycle(take(source, n))` to cap it. A `distinct` pull may itself never
finish on an infinite stream of previously seen items. Put an input bound
before that stage when termination matters.

### Bounding the source and the consumer

```sigil
import std.data.iter as it

fn main() -> Result[None, PipelineError]:
    let short = take(it.repeat(7), 3)
    print(try to_list(take(it.cycle(short), 5)))
    let bounded = take(it.repeat(7), 100)
    print(try to_list(it.distinct(bounded)))
    return Ok(None)
```

The first result is five sevens. The cache holds at most three items.
The second result is `[7]` after at most 100 input items. Moving `take`
outside `distinct` changes the guarantee. For instance,
`take(it.distinct(it.repeat(7)), 2)` never obtains a second distinct key.
A source cap placed after a stage that can already stall cannot fix that
stage. A bound on items also says nothing about the size of each item.

### Lint candidates

Start with a conservative linter prototype for an eager terminal draining
a provably infinite input, such as `to_list(it.cycle(it.repeat(7)))`.
Also diagnose a request for two distinct items from indefinite repetition
of one immutable integer literal. Require resolved stdlib symbols and a
proof over the complete pipeline, including aliases only when their
identity and intervening uses are known. Do not flag unknown generators,
finite counts, empty cycles or `take(it.cycle(it.repeat(7)), 5)`.
Report the unlimited stage, its consumer and the relevant placement of
`take`. Do not rewrite a pipeline or insert a hidden limit. Warnings
do not alter typing or the runtime failure contract.

## Alternatives considered and decisions

Rewinding `cycle` would repeat effects and cannot work for a consumed
cursor. A cache preserves its observed values. Keep only the five additions
above alongside the initial five. Defer grouping, general flat mapping,
partitioning, scans, async stages and additional terminals.

## Validation

Test cursor aliases, mutation, early termination, empty sources, predicate
order and failure during an incomplete window. Count upstream pulls under
`take(0)` and after exhaustion. Verify one-item cycles, duplicates crossing
chunk boundaries, hash collisions and index overflow at the final pull.
In `tests/benchmarks/` compare handwritten loops and pipelines at increasing
input sizes in both build modes. Measure time, allocations and peak RSS.
Bounded stages should plateau for fixed windows and a discarding consumer.
For distinct and cycle, plot retained bytes against unique and cached counts.

## Revision history

### Update — 2026-12-28

- Added `flatten`, `enumerate`, `distinct`, `cycle` and `repeat` to the six original
  adapters.
- Documented input bounds and candidate lint warnings for unbounded consumption,
  including a distinct pull that cannot finish.
- Indexed the proposal under `collections`, `errors` and recorded prerequisites for
  implementation planning.

### Update — 2026-12-29

- Moved pairing to the proposed SEP-029 builtin so collections and
  iterators share one public name with the matrix overload.
- Accepted the lazy adapters. Iterator consumption still follows SEP-028.
