# Result and `try`

**Status: implemented.** See [SEP-018](../../proposals/018-result-and-try.md).

`Result[T, E]` represents either a successful `T` or an error `E`. A `try`
expression unwraps success and propagates failure to the surrounding function.
`try:` blocks can recover matching `Err` values and always run their `finally`
block.
`return` is not allowed inside `finally`; return from the protected block or a
`catch` instead, and cleanup still runs. Handler-clause `abort` is also invalid
inside `finally`.
This makes failure explicit in a function's return type rather than relying on
an implicit exception channel.

```sigil
fn parse_count(text: string) -> Result[int32, string]:
    return Ok(1)

fn main() -> Result[int32, string]:
    let count = try parse_count('1')
    return Ok(count)
```

The corpus program covers constructors, propagation, Result patterns, handlers,
and `finally`: [`17-result-and-try.sl`](../../examples/03-advanced/17-result-and-try.sl).

[Previous: Protocols](02-protocols.md) | [Advanced](README.md) | Next: [Junctions](04-junctions.md)
