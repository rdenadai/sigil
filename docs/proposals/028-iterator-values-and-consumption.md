---
sep: 028
status: implemented
proposed: 2026-09-21
approved: 2026-09-22
implemented: 2026-09-29
superseded-by:
categories: [collections, errors]
depends-on: [006, 009, 018]
related: [029, 041]
---
# Iterator Values and Consumption

> **Status:** implemented. Supported collection, array, map, tuple, range, and
> string sources share single-pass iterator values with mutation-aware errors.

**Guide:** [Iterators and Lazy Pipelines](../lang/04-expert/07-iterators.md). **Example:** [`26-iterators.sl`](../examples/04-expert/26-iterators.sl).

## Motivation

Lazy pipelines need a shared cursor contract before adapters, terminals, or
future generators can be implemented. A collection-specific loop is not enough
for a value that can be stored, returned, captured, partially consumed, and
later resumed.

This SEP defines the public iterator value without defining generators. It
keeps the representation compiler-owned while giving the language a stable
semantic boundary that a future generator can implement.

## Syntax

`Iterator[T]` is a public type for annotations, parameters, returns, locals,
and captures. Users obtain one through `iter(source)` or a lazy pipeline stage;
there is no public constructor or record literal for iterator state.

```sigil
fn cursor(values: list[int32]) -> Iterator[int32]:
    return iter(values)

let values = [1, 2, 3]
let cursor = iter(values)
```

Manual consumption uses `next(iterator)`:

```sigil
fn first(values: list[int32]) -> Result[Option[int32], PipelineError]:
    let cursor = iter(values)
    return next(cursor)
```

`next` accepts only `Iterator[T]`, never a concrete source. Passing a source
directly would create a new cursor on every call and would not advance one
shared cursor. `iter` and `next` are reserved builtins; iterator state remains
compiler-owned and non-constructible.

The first source set is:

- `list[T]`, `set[T]`, and `array[T, N]`, yielding `T`;
- `map[K, V]`, yielding immutable `Entry[K, V]`;
- integer ranges, yielding their integer element type;
- strings, yielding `char` per the Unicode string contract in [SEP 005](005-strings.md);
- homogeneous tuples, yielding their element type.

Fixed tuples, also those whose elements share one type, are rejected.

Implementation supports homogeneous variadic tuples, lists, sets, arrays,
integer ranges, UTF-8 string code points, and insertion-ordered map entries.
Mutable collection changes invalidate existing iterators with a sticky
`PipelineError`.

Every lazy operation accepts either a supported concrete source or an
`Iterator[T]`. A concrete source creates a fresh cursor for that call. An
Iterator argument consumes its existing shared cursor. Therefore
`to_list(values)` starts at the beginning of `values`, while
`to_list(cursor)` consumes only values remaining in `cursor`.

Arrays use shared reference-backed handles and mutation versions, so aliases
observe the same source and iterator invalidation state.

## Semantics

### Lazy single-pass values

Iterator creation does not pull a source item and does not execute callbacks.
An iterator is single-pass, like a generator:

- Pulling advances one cursor.
- Aliases, copies, arguments, returns, and captures share the cursor.
- A second consumer receives only values remaining after the first consumer.
- Repetition requires creating a new iterator from the source.
- The iterator retains its source and callback captures until final release.
- Iterators are not hashable, freezable, or valid map/set keys.

```sigil
let cursor = values |> transform(double)
let first = cursor |> take(2) |> to_list()
let rest = cursor |> to_list()
```

`first` consumes two values. `rest` consumes only the remaining values.

### Pull result

The logical pull operation is:

```text
Iterator.next() -> Result[Option[T], PipelineError]
```

`Ok(value)`, with the `Option` holding the value, produces one owned value, `Ok(None)` means normal
exhaustion, and `Err(error)` means the iterator failed. Exhaustion and failure
must not share a boolean runtime state. After an error, the iterator is
sticky: every later pull through every alias returns the same error, and the
cursor never resumes or converts the error into exhaustion.

The concrete LLVM/C ABI is compiler-internal. It must still preserve the three
logical states, explicit ownership of output storage, and typed callback
trampolines. C runtime code must not inspect Sigil closure or record layouts.

### `for` consumption

`for` over an `Iterator[T]` is a terminal consumer of the same pull protocol:

```sigil
fn print_values(values: list[int32]) -> Result[None, PipelineError]:
    for value in iter(values):
        print(value)
    return Ok(None)
```

The enclosing function must return a compatible `Result[..., PipelineError]`, or
`Result[..., Error]`, which the error converts to as with `try` ([SEP-066](066-csv.md)).
Exhaustion exits normally. An iterator error propagates with `try`-equivalent
cleanup. `break`, `continue`, and `return` release the iterator at the correct
ownership boundary while preserving its shared cursor for aliases.

Each pull returns an owned current value. The loop body borrows that value; the
loop releases it exactly once after normal fallthrough, `continue`, `break`,
body return, or iterator-error propagation. The rule also applies to managed
`Entry` values and transformed callback output. A two-binding form supplies a
generated `int64` pull index and the current item; it is not tuple
destructuring. A pattern takes an item apart: `for (key, value) in iter(m)`
([SEP-006](006-control-flow.md#for)).

A loop over an object with `iter(self) -> Iterator[T]` is this loop over
`value.iter()`, and so is a pipeline stage or a list spread of one
([SEP-058](058-core-protocols.md#iteration)). Where `iter` gives
`Iterator[Entry[K, V]]`, as in `SortedMap`, a loop over the object gives the key with one
binding, and the key and the value with two, as a loop over a `map` does
([SEP-006](006-control-flow.md#for)). `for entry in value.iter()` gives the entries, and
`for index, entry in value.iter()` their index too. `iter(cursor)` of an iterator gives the
same cursor. `reversed(source)` gives an iterator that starts at the last element.

Existing direct `for` lowering over concrete sources may remain separate while
this protocol is introduced. Migration to one generic loop lowering is not a
requirement of this SEP.

### Mutation invalidation

Mutable sources store a mutation version. An iterator records the version at
creation and checks it before every pull. Any observable mutation invalidates
the iterator, including replacement of an existing element or map value,
insertion, removal, clear, rehash, and compaction. Mutations through aliases,
closures, callbacks, and methods are covered by the runtime check.

The next pull returns the canonical `source_mutated` error from SEP 018. This
is not normal exhaustion. Immutable ranges, strings, and tuples need no version
check. A no-op mutation that leaves source state unchanged does not increment
the version; a replacement with a different value does.

### Map entries

Map iteration preserves insertion order and yields one immutable value:

```sigil
let values = (
    users
    |> filter(lambda entry => entry.key > 10)
    |> transform(lambda entry => entry.value)
)
```

`Entry[K, V]` is not a tuple and does not freeze the source map. Its fields use
normal TypeOps ownership. Equality and hashing require both fields to support
the corresponding operation.

### Pipeline errors

SEP 018 owns the `PipelineError` record, its stable codes, and the native
`main` observation boundary. SEP 028 only specifies when an iterator produces
the `source_mutated` error.

## Alternatives considered

- Reinstate a public `Iterable` protocol first: rejected for this stage because
  user-defined dispatch and witness ownership would expand the ABI prematurely.
- Make iterators restartable: rejected because it would require replayable
  source recipes and rerun callbacks instead of matching generator semantics.
- Make a second consumption an error: rejected; shared single-pass exhaustion
  is the simpler generator-compatible behavior.
- Abort the process on iterator failure: rejected; mutation and bounds errors
  must compose with `Result`/`try`.

## Resolved questions

- SEP 018 provides the unit Result representation and native `main` observation
  required to expose an unhandled `PipelineError`.
- The exact public spelling is fixed as `iter(source)` and `next(iterator)`;
  a method form such as `cursor.next()` is not part of this SEP.
- Internal status values and C symbol names are implementation details; the
  runtime preserves value, exhaustion, and sticky error states.
- Direct `for` over a built-in source keeps its own lowering and does not use
  this protocol ([SEP-058](058-core-protocols.md#iteration)).

## Status

Implemented: supported tuple-, list-, set-, array-, range-, string-, and
map-backed iterators; shared single-pass cursors; `iter`, `next`, and iterator
`for`; mutation invalidation; error propagation through loops, handlers, and
native `main`. This SEP does not define `yield`, async behavior, or
user-defined iterators. [SEP-058](058-core-protocols.md#iteration) later made a
class with `iter()` a source of `for`. SEP-041 adds `yield` and `yield from`: generators
return the same public `Iterator[T]`, without changing the existing
single-pass cursor contract.

## See also

- [Collections and Generic Types](009-collections.md)
- [Result and Try](018-result-and-try.md)
- [Async and Await](023-async-await.md)
- [Generators and Yield](041-generators-and-yield.md)
- [Lazy Pipeline Operations](029-lazy-pipeline-operations.md)
- [Language guide](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded control flow, collections and Result propagation as prerequisites for
  iterator consumption.
- Removed the redundant frontmatter title so the index uses the document heading.

### Update — 2026-12-30

- Separated the settled questions from later work, and linked class iteration.
