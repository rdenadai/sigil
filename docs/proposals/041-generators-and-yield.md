---
sep: 041
status: implemented
proposed: 2026-10-08
approved: 2026-12-18
implemented: 2026-12-18
superseded-by:
categories: [collections, concurrency]
depends-on: [028]
related: [022, 040]
---
# Generators and Yield

> **Status:** implemented. `yield` and `yield from` parse, type check, and run
> natively on stackful fibers; see [Status](#status).

**Guide:** [Generators and Yield](../lang/04-expert/08-generators.md). **Example:** [`21b-generators.sl`](../examples/04-expert/21b-generators.sl).

## Motivation

`yield` describes a lazy single-pass sequence, not an async Task. SEP-023
originally grouped the two forms even though generator ownership and final
pulls belong to the `Iterator[T]` contract of SEP-028. This SEP gives
generators their own implementation boundary.

## Syntax

A function whose body contains `yield` is a generator. It declares
`Iterator[T]` as its return type:

```sigil
fn counter(start: int32) -> Iterator[int32]:
    let current: int32 = start
    loop current < start + 3:
        yield current
        current := current + 1

fn copies(values: list[int32]) -> Iterator[int32]:
    yield from values
```

```ebnf
yield_statement = "yield", [ "from" ], expression;
```

`yield` is a statement, not an expression, and always takes a value.
`yield value` requires a value assignable to `T` and converts it like an
assignment. There is no bare `yield`, and a generator cannot declare
`Iterator[None]`. `yield from source` accepts an `Iterator[T]` or any source
that `iter(source)` accepts: lists, sets, arrays, maps, ranges, strings, and
variadic tuples. The element type of the source must be `T` exactly; a string
gives `char` values and a map gives `Entry[K, V]` values. A bare `return` or
falling off the end finishes the generator. `return value` is invalid because
exhaustion carries no return payload.

`yield` and `yield from` are rejected inside `finally`: cleanup must finish
without suspending, including when the last iterator alias is dropped before
exhaustion. They are also rejected in a lambda and in an `async fn`.

Generators may be top-level functions, local functions, instance and static
methods, and generic functions. A local generator keeps its captures alive
while the iterator lives, and a method generator keeps `self` alive.

## Semantics

Calling a generator creates a cold `Iterator[T]`; execution starts at the
first pull. Each `next` or `for` pull runs until a `yield`, normal completion,
or an error. Aliases share one cursor and one set of locals, not multi-shot
snapshots.

Dropping the last iterator alias of a suspended generator resumes it once at
its pending `yield`, which then acts like a bare `return`: `finally` blocks run
exactly once and suspended locals are released. A generator that never
started only releases its arguments.

A generator body is checked like a function returning
`Result[None, PipelineError]`. A `for` loop over an iterator, `try` on a
`Result[_, PipelineError]` such as `next(cursor)`, and `yield from` end the
generator with that error. The error is sticky according to SEP-028: every
later pull through every alias returns it. EOF is `Ok(None)`, not an error.
`try` on another error type is rejected; handle such errors inside the body. A
generator of a `std` module ends with an error of its own in the same way: `try` on a
`Result[_, PipelineError]` that the module built ([SEP-066](066-csv.md)).

The consumer runs between pulls and may change a mutable source. A `for` loop
over a list, set, or array whose body yields therefore pulls a checked cursor,
as `iter(source)` does. Any change to the collection during such a loop, by the
consumer or by the generator body itself, ends the generator with
`source_mutated`. An ordinary function tolerates a change made by its own loop
body; a generator loop that yields does not. A loop that does not yield, and
any loop inside `finally`, keeps the direct loop. `yield from` over a concrete
source behaves like a loop that yields.

A generator that pulls itself while it runs, directly or through other
generators, stops the program with "generator pulled itself while running".

### Effects

Pulling an `Iterator[T]` cannot perform an effect. A generator declares no
effects, and calling a function with the compiler-owned `Blocking` effect
(SEP-022), such as `input()`, is rejected. A `handle` that discharges its
effects inside the generator is allowed when no `yield` sits lexically inside
the handled computation or its clauses. Any other `perform` is an unhandled
effect. `print()` is still permitted for consistency with ordinary synchronous
functions, but it can block a Task that pulls the iterator. "Pure" here means
effect-set pure, not free of all observable side effects. When the C boundary
of SEP-038 lands, a generator may call only externs declared without effects,
by the same rule.

Effectful pulls would need an explicit effect-bearing `Iterator[T]` type so
operations cannot become hidden behind a lazy cursor; that type is not defined
here. SEP-022 also rejects effectful `transform` and `filter` callbacks when
building a lazy source, so `yield from` cannot hide their effects in an
ordinary `Iterator[T]`.

### Diagnostics

| Code | Meaning |
|---|---|
| `E0326` | `yield` outside a generator body (top level, lambda, `finally`, `async fn`), a generator without an `Iterator[T]` return type, or `Iterator[None]` |
| `E0327` | A generator returns a value |
| `E0328` | A generator declares effects, calls a blocking function, or yields inside a `handle` |

A yielded value of the wrong type is the general mismatch `E0300`.

## Lowering

Generators use the stackful fibers of SEP-040 (`src/runtime/fiber/`), the same
mechanism as Tasks; there is no state-machine transform. A generator
`fn g(args) -> Iterator[T]` lowers to four LLVM functions:

- `g` keeps the declared signature. It copies its arguments into a heap frame,
  taking a reference to each (the closure environment for local functions,
  `self` for methods), and returns `sigil_generator_new(entry, release, frame,
  type_ops)`.
- `g.generator` is the body, compiled like a function returning
  `Result[None, PipelineError]` that borrows the arguments of the frame.
  `yield` stores an owned value in a slot and calls
  `sigil_generator_yield(slot)`. The call returns 1 when the iterator was
  released instead of pulled, and the body then takes the path of a bare
  `return`, so the existing return lowering runs `finally` blocks and releases
  managed locals.
- `g.generator.entry(frame)` runs on the fiber, calls the body with the
  arguments of the frame, and reports an `Err` with `sigil_generator_fail`.
- `g.generator.release(frame)` drops the references of the frame and frees it.

The C runtime (`fiber/generator.c`, internal and unstable) creates the fiber on
the first pull and frees it as soon as the body finishes. The iterator in
`iterator.c` gains a pull hook, so programs without generators do not link
fiber code. The driver links `fiber/fiber.c` and `fiber/generator.c` only when
a module defines a generator (`uses_generators` in the analysis result).

A generator body runs on the 1 MiB stack of its fiber, so deep recursion inside
a generator overflows sooner than on the main stack. Each started, unfinished
generator holds one fiber stack. Fibers are not available on Windows yet
(SEP-040), so neither are generators.

## Alternatives considered

- Introduce `Generator[T]`. Rejected because SEP-028 already exposes
  `Iterator[T]` for stored, captured, shared cursors.
- Make generators an async feature. Rejected because pulling a synchronous
  iterator neither schedules a Task nor requires an event loop.
- Lower generators to a state machine. Rejected in favor of the fibers already
  built for Tasks; one suspension mechanism keeps the ownership rules in one
  place.
- Allow a bare `yield` for `Iterator[None]`. Deferred: no use case needs it in
  the first version.
- Keep the direct loop for a `for` over a list inside a generator. Rejected:
  the consumer runs between pulls, so a change to the list must be detected.

## Status

Implemented end to end: parser, grammar, analyzer rules, LLVM lowering, the
fiber-backed runtime, and native execution checked with AddressSanitizer. The
example [`21b-generators.sl`](../examples/04-expert/21b-generators.sl) runs
and is checked against its expected output. Windows is not supported, as for
all fiber code.

## See also

- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Lazy Pipeline Operations](029-lazy-pipeline-operations.md)
- [Async and Await](023-async-await.md)
- [Algebraic Effects](022-effects.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Generators in the language guide](../lang/04-expert/08-generators.md)

## Revision history

### Update — 2026-12-28

- Recorded the iterator protocol as the basis for generators and linked executor and
  effect semantics.
