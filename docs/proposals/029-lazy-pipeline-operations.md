---
sep: 029
title: Lazy Pipeline Operations
status: proposed
proposed: 2026-09-21
approved:
implemented:
superseded-by:
---
# Lazy Pipeline Operations

> **Status:** proposed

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
| Select | `where(source, p)` | `source |> where(p)` | `Iterator[T]` |
| Discard | `drop(source, n)` | `source |> drop(n)` | `Iterator[T]` |
| Limit | `limit(source, n)` | `source |> limit(n)` | `Iterator[T]` |
| Materialize | `to_list(source)` | `source |> to_list()` | `Result[list[T], PipelineError]` |
| Reduce | `reduce(source, seed, f)` | `source |> reduce(seed, f)` | `Result[A, PipelineError]` |
| Effect | `for_each(source, f)` | `source |> for_each(f)` | `Result[None, PipelineError]` |

Source is always the first direct-call argument. Pipe syntax inserts the left
expression into that position.

`next(iterator)` is the manual consumer defined by SEP 028. It is not a lazy
adapter and is not a pipeline stage; it consumes exactly one value from the
shared cursor and returns `Result[Option[T], PipelineError]`.

```sigil
let rows = to_list(
    limit(
        transform(
            where(records, is_active),
            normalize,
        ),
        100,
    ),
)

let rows = records
    |> where(is_active)
    |> transform(normalize)
    |> limit(100)
    |> to_list()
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
let first = to_list(limit(cursor, 10))
let rest = to_list(cursor)       # remaining values from shared cursor
```

## Semantics

### Lazy adapters

`transform`, `where`, `drop`, and `limit` create lazy adapters. They do not
pull, invoke callbacks, or allocate an intermediate collection when created.
Each consumed item moves through the adapter chain in source order.

- `transform` accepts `T -> U` and produces `U`.
- `where` accepts `T -> bool` and preserves accepted `T` values.
- `drop(n)` discards `n` values after earlier stages have run.
- `limit(n)` stops upstream consumption after `n` accepted values.
- `limit(0)` performs no source pull and invokes no callback.
- No callback executes more than once for a consumed item.

Adapters use O(1) pipeline memory. `to_list()` is the explicit materialization
boundary and returns an independent list.

### Terminals

`to_list`, `reduce`, and `for_each` consume the shared iterator. They return
`Result` because source invalidation and bounds failures are not exhaustion.

- `to_list` returns `Ok(list[T])`; the list remains valid after source or
  iterator destruction.
- `reduce` is a left fold using `(A, T) -> A`; an empty source returns `Ok(seed)`.
- `for_each` accepts `T -> None`, invokes the callback once per consumed value,
  and returns `Ok(None)` after exhaustion.
- All terminals release current values, callbacks, accumulators, and partial
  output exactly once on success, short circuit, or error.

A terminal may be followed by an ordinary scalar pipe after an explicit
`try` boundary:

```sigil
fn report(records: list[Record]) -> Result[None, PipelineError]:
    let rows = try records |> where(is_active) |> to_list()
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

`drop` and `limit` accept integer counts. A literal negative count is an
analyzer error. A dynamic negative count creates an Iterator in a sticky
pending-failure state; its first pull returns `Err` before the first source
pull or callback, with code `negative_drop` or `negative_limit`. Later pulls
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
- Use `map`, `filter`, `take`, `skip`, `collect`, `fold`, and `each`: rejected in
  favor of descriptive names that avoid collision with the `map[K, V]` type and
  existing identifiers.
- Materialize each stage as a collection: rejected because it defeats bounded
  memory for large sources.
- Propagate any callback `Result` automatically: rejected without Union/error
  composition and explicit user intent.

## Open questions

- The Iterator SEP must settle the internal pull status and ownership ABI.
- SEP 018 reserves the unit representation and native observation needed for
  `PipelineError`; this SEP cannot provide `for_each` or fallible Iterator
  `for` until those reserved language features exist.
- Exact analyzer diagnostics and error message wording should be fixed with
  tests before the SEP moves to `accepted`.
- Allocation failure codes must be defined or excluded from this contract.

## Status

Proposed. Depends on the implemented Result/try semantics in SEP 018 and on
SEP 028 for iterator values. Its fallible `None`-returning operations remain
blocked by the reserved `Result[None, E]` representation and `main` boundary.

## See also

- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Pipe Operator](../lang/02-intermediate/011-pipe.md)
- [Collections and Generic Types](../lang/02-intermediate/009-collections.md)
- [Result and Try](../lang/03-advanced/018-result-and-try.md)
- [Language reference](../lang/README.md)
- [SEP index](../SEP-INDEX.md)
