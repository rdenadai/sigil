# Algebraic Effects

**Availability: partial.** [SEP-022](../../proposals/022-effects.md) defines
the accepted design. Synchronous handlers run natively with multi-shot and
ownership coverage; lowering still rejects some valid compositions. Async Task
integration is specified in [SEP-023](../../proposals/023-async-await.md).
Selected `complex` and union operation values are clone-safe, including some
nested forms; see the [SEP-033 coverage notes](../../proposals/033-surface-ergonomics.md#partial-effect-integration).

Effects declare operations a computation may perform without hard-coding the
implementation. A handler intercepts operations and can resume the computation
or abort it with a compatible value. Continuations are multi-shot: a handler
can resume the same suspended operation more than once, cloning the suspended
locals while sharing heap objects. The handler stays active during each
resumed branch.
Each completed clone and the discarded original run their due `finally` once.
Cleanup cannot `perform` or call a function with user effects; pure calls such
as `print()` remain valid.
In synchronous code, `input()` and helpers carrying only `Blocking` may run in
cleanup. `return` and handler-clause `abort` inside `finally` are rejected.
Loops over `Iterator[T]` are also rejected in `finally` because they can fail
with `PipelineError`. Loops over collections, ranges, and strings remain valid.
Any `try` expression in `finally` must be covered by an exhaustive catch inside
cleanup.

## Surface ergonomics

Integration with [SEP-033](../../proposals/033-surface-ergonomics.md) is
partial. Supported destructuring evaluates the initializer before publishing
bindings or writing destinations; each resumed branch applies the pattern to
its own result. Tests cover aborts and selected list, record, and call spreads
across effects. Optional method arguments can include multiple operations and
selected nested expressions. Effectful optional access and fallback support
selected scalar and managed values, but not all operand types or expression
shapes; see the SEP-033 coverage notes and
[operators](../01-basics/05-operators.md).

```sigil
# Design shape:
effect IO:
    fn read(prompt: string) -> string:
        ...

fn greet() -> string & {IO}:
    return perform IO.read('name?')

fn main() -> None:
    let result: string = handle greet():
        effect IO.read(prompt):
            let first: string = resume 'Ana'
            let second: string = resume 'Bia'
            return first
    print(result)
```

The runnable example is [`20-effects.sl`](../../examples/04-expert/20-effects.sl).
`IO` is a user-declared effect, unrelated
to the proposed `std.io` module in
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md). `Blocking`
is a separate compiler-owned, non-performable effect inferred from `input()`
and propagated through callables; future async functions reject it.

[Expert](README.md) | Next: [Async](02-async.md)
