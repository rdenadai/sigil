---
sep: 029
status: implemented
proposed: 2026-09-21
approved: 2026-09-22
implemented: 2026-09-29
superseded-by:
categories: [collections, errors]
depends-on: [011, 028]
related: [022, 041, 105]
---
# Lazy Pipeline Operations

> **Status:** implemented. Direct `take`, `skip`, `transform`, and `filter` calls
> are implemented as lazy iterator adapters. `to_list` and `reduce` provide
> materialization and folding terminals.

**Guide:** [Lazy pipelines](../lang/04-expert/07-iterators.md#stages). **Example:** [`27-lazy-pipeline.sl`](../examples/04-expert/27-lazy-pipeline.sl), [`27b-pipeline-stages.sl`](../examples/04-expert/27b-pipeline-stages.sl).

## Motivation

The pipe operator currently describes scalar forwarding, while collection
pipes have no complete semantic or runtime model. Sigil needs explicit lazy
operations that can process millions of values without materializing every
intermediate result.

This SEP defines the operation vocabulary and evaluation rules. Iterator state,
source ownership, invalidation, and `for` consumption belong to SEP 028.

## Syntax

Pipeline operations are reserved builtins. `map` remains the collection type
constructor in `map[K, V]`; it is not a pipeline operation.

| Operation | Direct form | Pipe form | Result |
|---|---|---|---|
| Create cursor | `iter(source)` | N/A | `Iterator[T]` |
| Transform | `transform(source, f)` | `source |> transform(f)` | `Iterator[U]` |
| Select | `filter(source, p)` | `source |> filter(p)` | `Iterator[T]` |
| Discard | `skip(source, n)` | `source |> skip(n)` | `Iterator[T]` |
| Limit | `take(source, n)` | `source |> take(n)` | `Iterator[T]` |
| Materialize | `to_list(source)` | `source |> to_list()` | `Result[list[T], PipelineError]` |
| Reduce | `reduce(source, seed, f)` | `source |> reduce(seed, f)` | `Result[A, PipelineError]` |
| Effect | `each(source, f)` | `source |> each(f)` | `Result[None, PipelineError]` |

Source is always the first direct-call argument. Pipe syntax inserts the left
expression into that position.

`next(iterator)` is the manual consumer defined by SEP 028. It is not a lazy
adapter and is not a pipeline stage; it consumes exactly one value from the
shared cursor and returns `Result[Option[T], PipelineError]`.

```sigil
let rows = to_list(
    take(
        transform(
            filter(records, is_active),
            normalize
        ),
        100
    )
)

let rows = (
    records
    |> filter(is_active)
    |> transform(normalize)
    |> take(100)
    |> to_list()
)
```

Every operation accepts either a supported concrete source or an
`Iterator[T]`. Passing a concrete source creates a fresh iterator for that
operation. Passing an Iterator consumes its shared cursor. This means direct
calls are not all aliases of one hidden cursor:

For a `string` source, `T` is `char`, not `byte`. UTF-8 decoding happens at
the iterator boundary, so adapters never receive partial UTF-8 sequences or
continuation bytes. String sources are immutable and do not require mutation
invalidation checks.

```sigil
let all_rows = to_list(records)  # fresh cursor from records
let cursor = records |> transform(normalize)
let first = to_list(take(cursor, 10))
let rest = to_list(cursor)       # remaining values from shared cursor
```

### Proposed builtin extension

The following forms are proposed. The implemented stages above keep
their current behavior. No import is required.

| Direct call | Pipe form | Lazy result for sources of T and V |
| --- | --- | --- |
| `zip(xs, ys)` | `xs \|> zip(ys)` | `Iterator[tuple[T, V]]` |
| `zip(xs, ys, f)` | `xs \|> zip(ys, f)` | `Iterator[U]` for a callback taking T and V and returning U |

Each argument can independently be a supported concrete source or an
iterator. Create a fresh cursor for each concrete argument and share
existing cursors. Resolve arity after pipe insertion. A third argument
must be a binary callback, never a third source. Apply the same inference
and effect rules as lazy `transform`. A returned Result remains data.

Pull nothing on construction or under `take(0)`. For each request pull
left, then right. Stop at the shorter input. If the left ends or fails,
leave the right untouched. If the right ends or fails, release the already
consumed left item. Preserve the first error through the shared cursor.
Yield a pair or call the callback once per complete pair. Use constant
scratch space and release both cursors on final drop.

```sigil
fn multiply(price: int32, count: int32) -> int32 & {}:
    return price * count

fn main() -> Result[None, PipelineError]:
    let prices = [3, 5, 7]
    let counts = [2, 4]
    print(try to_list(zip(prices, counts)))  # [(3, 2), (5, 4)]
    print(try to_list(prices |> zip(counts, multiply)))  # [6, 20]
    return Ok(None)
```

Test both spellings with unequal lengths, empty sources, errors on either
side and early termination. Passing the same cursor twice pairs successive
items. A cursor over [1, 2, 3] yields only (1, 2) and consumes 3 on the
final request. Verify that a third collection produces a callback diagnostic.

[SEP-105](105-matrix-scalar-mapping.md) also proposes indexed
`itransform` and eager matrix overloads. Matrix `zip` requires a callback
and broadcasts both shapes. The lazy rules below apply to iterator sources.

## Semantics

### Lazy adapters

`transform`, `filter`, `skip`, and `take` create lazy adapters. They do not
pull, invoke callbacks, or allocate an intermediate collection when created.
Each consumed item moves through the adapter chain in source order.

- `transform` accepts `T -> U` and produces `U`.
- `filter` accepts `T -> bool` and preserves accepted `T` values.
- `skip(n)` discards `n` values after earlier stages have run.
- `take(n)` stops upstream consumption after `n` accepted values.
- `take(0)` performs no source pull and invokes no callback.
- No callback executes more than once for a consumed item.

A lambda written as the callback of `transform`, `filter`, `reduce`, or `each`
takes the types of its unannotated parameters from the stage: the element type of
the source and, for `reduce`, the type of the seed. `filter` expects a `bool`,
`reduce` the seed type, and `each` drops the value of the body. `transform` takes
its result type from the body. A parameter written with another type is an error
(`E0307`): the stage does not widen it.

**Effect typing ([SEP-022](022-effects.md)):** because
`Iterator[T]` carries no effect set, `transform` and `filter` require
effect-set-pure callbacks at adapter creation. A callback with a user-declared
effect or inferred `Blocking` is rejected even when imported or passed through
a generic function; pulling the iterator later cannot hide such effects.
Synchronous `print()` remains permitted under SEP-022's explicit exception.

Adapters use O(1) pipeline memory. `to_list()` is the explicit materialization
boundary and returns an independent list.

### Terminals

`to_list`, `reduce`, and `each` consume the shared iterator. They return
`Result` because source invalidation and bounds failures are not exhaustion.

- `to_list` returns `Ok(list[T])`; the list remains valid after source or
  iterator destruction.
- `reduce` is a left fold using `(A, T) -> A`; an empty source returns `Ok(seed)`.
- `each` accepts `T -> None`, invokes the callback once per consumed value,
  and returns `Ok(None)` after exhaustion.
- All terminals release current values, callbacks, accumulators, and partial
  output exactly once on success, short circuit, or error.

Under SEP-022, the analyzer propagates callback effects from `reduce` and `each`
when the terminal runs. An async caller rejects a terminal callback
with `Blocking`; a user effect must be handled or declared at that call site.
The returned `Result` does not carry pending callback effects.

A terminal may be followed by an ordinary scalar pipe after an explicit
`try` boundary:

```sigil
fn report(records: list[Reading]) -> Result[None, PipelineError]:
    let rows = try records |> filter(is_active) |> to_list()
    print(len(rows))
    let output = try records |> reduce(0, count)
    print(output)
    return Ok(None)
```

A later collection stage is rejected because the terminal result is no longer
an `Iterator[T]`. Scalar stages receive the unwrapped value after `try`, not
the Result container.

### Callback Results

Base callbacks are non-fallible. If a callback returns `Result[U, E]`, that
value is ordinary data and the pipeline type is `Iterator[Result[U, E]]`.
There is no implicit error merging or propagation:

```sigil
let parsed: Iterator[Result[Event, ParseError]] = lines |> transform(parse)
```

`try_transform` and other fallible callback adapters are deferred until a
non-Union error composition design exists.

### Count validation

`skip` and `take` accept integer counts. A literal negative count is an
analyzer error. A dynamic negative count creates an Iterator in a sticky
pending-failure state; its first pull returns `Err` before the first source
pull or callback, with code `negative_skip` or `negative_take`. Later pulls
return the same error.

### Scalar pipe interaction

Scalar stages retain the rules of SEP 011. Analyzer normalization must keep
pipeline stages distinct from ordinary scalar calls and must not lower them to
legacy synthetic `map` or `collect` calls.

Existing implicit collection mapping is intentionally removed. A program such
as `values |> double` receives a targeted migration diagnostic telling the
author to write `values |> transform(double)`. Scalar values keep the ordinary
`value |> double` behavior. Existing `|> collect` syntax is replaced by
`|> to_list()`; no eager compatibility alias is retained.

Adapter callback captures remain owned by the Iterator, not by an individual
terminal. A terminal releases only its local references; an aliased Iterator
continues to own its adapter chain until its final release. `to_list` copies or
retains each managed yielded value into independent list storage before the
source item is released.

Callbacks are statically typed as non-fallible. A callback Result is ordinary
data. A runtime trap or unsupported callback operation remains the existing
process-level failure boundary and must release compiler-owned temporaries
before the trap; it is not silently converted to `PipelineError`.

## Alternatives considered

- Implicitly map every collection through a scalar pipe: rejected because it
  hides allocation/laziness and makes ordinary collection calls ambiguous.
- Use `map`, `collect`, or `fold` for the operations covered by `transform`,
  `to_list`, and `reduce`: rejected because `map[K, V]` is already a collection
  type and the selected names make lazy behavior and terminal boundaries
  explicit. `filter`, `take`, `skip`, and `each` are the adopted operation names.
- Materialize each stage as a collection: rejected because it defeats bounded
  memory for large sources.
- Propagate any callback `Result` automatically: rejected without Union/error
  composition and explicit user intent.

## Related contracts

- SEP 028 defines the internal pull and ownership contract; SEP 018 defines
  `PipelineError` and native observation.
- Allocation failures remain process-level runtime failures under SEP 018 and
  are not converted into `PipelineError` values.

## Status

Implemented. `take`, `skip`, `transform`, and `filter` accept supported concrete
sources or `Iterator[T]` and return lazy adapters. `to_list`, `reduce`, and
`each` consume shared cursors and return `Result` values. Direct and pipe forms,
mutation errors, dynamic negative-count errors, and native error observation
are covered by the compiler pipeline. Allocation failures remain process-level
runtime failures, not pipeline errors.

## See also

- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Pipe Operator](011-pipe.md)
- [Collections and Generic Types](009-collections.md)
- [Result and Try](018-result-and-try.md)
- [Language guide](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded pipe forwarding and iterator consumption as the basis for lazy stages.
- Removed the redundant frontmatter title so the index uses the document heading.

### Update — 2026-12-29

- Linked the proposed SEP-105 overloads to distinguish eager matrix
  evaluation from the implemented lazy iterator contract.
- Defined both lazy `zip` forms here so pair creation and combination
  share one cursor contract without a separate library alias.

### Update — 2026-12-30

- Renamed a section that holds no open question.
