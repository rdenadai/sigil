---
sep: 041
status: proposed
proposed: 2026-10-08
approved:
implemented:
superseded-by:
---
# Generators and Yield

> **Status:** proposed. `yield` and `yield from` remain reserved syntax.

## Motivation

`yield` describes a lazy single-pass sequence, not an async Task. SEP-023
originally grouped the two forms even though generator ownership and final
pulls belong to the `Iterator[T]` contract of SEP-028. This SEP gives
generators their own implementation boundary.

## Syntax

A function containing `yield` declares `Iterator[T]` as its return type:

```sigil
fn counter(start: int32) -> Iterator[int32]:
    let current: int32 = start
    loop current < start + 3:
        yield current
        current := current + 1

fn copies(values: list[int32]) -> Iterator[int32]:
    yield from values
```

`yield value` requires a value assignable to `T`. Bare `yield` is valid only
for `Iterator[None]`. `yield from source` accepts a supported concrete source
or an `Iterator[T]`, just like `iter(source)` and the lazy pipeline operations.
An explicit bare `return` or fallthrough ends the generator; `return value`
is invalid because iterator exhaustion carries no return payload.
`yield` and `yield from` inside a `finally` block of the same generator are
rejected: cleanup must finish without suspending, including when the last
iterator alias is dropped before exhaustion.

## Semantics

Calling a generator creates a cold `Iterator[T]`; execution starts at the
first pull. Each `next` or `for` pull runs until a `yield`, normal completion,
or an error. Aliases share one cursor and one set of captured locals, not
multi-shot snapshots. Dropping the last iterator alias releases suspended
locals and runs due cleanup. `yield from` consumes an existing Iterator or
creates a fresh cursor from a concrete source. Failures of a delegated
iterator follow `Result[Option[T], PipelineError]` and remain sticky according
to SEP-028; EOF is `Ok(None)`, not an error.

The first generator contract has no user-declared algebraic effects and no
compiler-owned `Blocking` effect (SEP-022). `yield` inside `async fn`,
`perform` inside a generator, and an indirect blocking helper called on pull
are rejected. Effectful pulls would need an explicit effect-bearing
`Iterator[T]` type so operations cannot become hidden behind a lazy cursor;
that type is not defined here. SEP-022 also rejects effectful `transform` and
`filter` callbacks when building a lazy source, so `yield from` cannot hide
their effects in an ordinary `Iterator[T]`. `print()` is still permitted for
consistency with ordinary synchronous functions, but it can block a Task that pulls the
iterator. "Pure" here means effect-set pure, not free of all observable side
effects. Generator suspension shares frame/lifetime techniques with SEP-022
but is a single-pass iterator, not a Task or a multi-shot effect.

## Alternatives considered

- Introduce `Generator[T]`. Rejected because SEP-028 already exposes
  `Iterator[T]` for stored, captured, shared cursors.
- Make generators an async feature. Rejected because pulling a synchronous
  iterator neither schedules a Task nor requires an event loop.

## Status

This design is proposed; no generator parsing, analysis, LLVM lowering, or
native execution exists. The canonical example
[`21b-generators.sl`](../examples/04-expert/21b-generators.sl) stays an
explicit strict parser xfail until those stages work. SEP-028 remains
implemented for existing iterator sources; it does not imply generator
availability.

## See also

- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Lazy Pipeline Operations](029-lazy-pipeline-operations.md)
- [Async and Await](023-async-await.md)
- [Algebraic Effects](022-effects.md)
