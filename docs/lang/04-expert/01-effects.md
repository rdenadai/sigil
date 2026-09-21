# Algebraic Effects

**Status: reserved.** See [SEP-022](../../proposals/022-effects.md).

Effects declare operations a computation may perform without hard-coding the
implementation. A handler intercepts operations and can resume the computation
or abort it with a compatible value.

```sigil
# Proposed shape:
effect IO:
    fn read(prompt: string) -> string

fn greet() -> string & {IO}:
    return perform IO.read('name?')
```

The design is represented by [`20-effects.sl`](../../examples/04-expert/20-effects.sl),
which is currently reserved syntax.

[Expert](README.md) | Next: [Async](02-async.md)
