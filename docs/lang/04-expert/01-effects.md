# Algebraic Effects

**Availability: reserved.** [SEP-022](../../proposals/022-effects.md) has an
accepted design, but effect declarations, handlers, and continuations are not
yet accepted by the parser or executable.

Effects declare operations a computation may perform without hard-coding the
implementation. A handler intercepts operations and can resume the computation
or abort it with a compatible value. Continuations are multi-shot: a handler
can resume the same suspended operation more than once, cloning the suspended
locals while sharing heap objects. The handler stays active during each
resumed branch.

```sigil
# Proposed shape:
effect IO:
    fn read(prompt: string) -> string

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

The design is represented by [`20-effects.sl`](../../examples/04-expert/20-effects.sl),
which remains a strict parser xfail. `IO` is a user-declared effect, unrelated
to the proposed `std.io` module in
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md). `Blocking`
is a separate compiler-owned, non-performable effect inferred from `input()`
and propagated through callables; future async functions reject it.

[Expert](README.md) | Next: [Async](02-async.md)
