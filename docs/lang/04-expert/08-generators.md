# Generators and Yield

**Status: implemented.** [SEP-041](../../proposals/041-generators-and-yield.md)
defines the design. Generators run natively on x86-64 and aarch64; Linux is
tested, macOS is best effort, and Windows is not supported yet.

A generator is a function that contains `yield`. It returns an
[`Iterator[T]`](07-iterators.md), so `for`, `next`, and lazy pipelines accept
it like any other iterator.

## Produce Values on Demand

```sigil
fn counter(start: int32) -> Iterator[int32]:
    let current: int32 = start
    loop current < start + 3:
        yield current
        current := current + 1

fn repeat(values: list[int32]) -> Iterator[int32]:
    yield from values
    yield from counter(100)
```

Calling `counter(10)` runs nothing yet. The body starts on the first pull and
pauses at each `yield` until the next pull. `yield from` passes on every value
of a collection, a range, a string, or another iterator. Its element type must
match the generator exactly.

`yield` is a statement and always takes a value. A bare `return` or the end of
the body finishes the generator; a generator cannot return a value.

## Stop Early and Clean Up

```sigil
fn lines(names: list[string]) -> Iterator[string]:
    try:
        for index, name in names:
            yield `{index}: {name}`
    finally:
        print('lines released')
```

When the consumer stops early with `break`, or drops the last reference to the
iterator, the generator finishes at its paused `yield`. Its `finally` blocks
run once and its values are released. A `yield` inside `finally` is rejected.

Run [`21b-generators.sl`](../../examples/04-expert/21b-generators.sl):

```text
10
11
12
4
5
100
101
102
0: Ana
1: Bia
lines released
[1, 4, 9]
```

## Errors

A generator body may use `try` on a `PipelineError`, such as `try next(cursor)`.
The error ends the generator, and every later pull reports the same error.

A `for` loop over a list, set, or array whose body yields checks its source.
Any change to the collection during that loop ends the generator with
`source_mutated`. This holds whether the consumer changes the collection
between pulls or the generator body changes it itself. An ordinary function
loop does not report its own changes, so this is a difference to keep in mind.

## Rules

- The return type must be `Iterator[T]`, and `T` cannot be `None`.
- `yield` is rejected in a lambda, in `finally`, and in an `async fn`.
- A generator declares no effects and cannot call a blocking function such as
  `input()`. A `handle` inside the body is allowed when no `yield` sits inside
  it. `print()` is allowed.
- Generators may be local functions, methods, static methods, and generic
  functions.
- A generator that pulls itself while it runs stops the program.

[Previous: Iterators](07-iterators.md) | [Expert](README.md) | Next: [C functions](09-c-ffi.md)

Designed in: [SEP-041: Generators and Yield](../../proposals/041-generators-and-yield.md).
