# Result and `try`

**Status: partial.** See [SEP-018](../../proposals/018-result-and-try.md).

`Result[T, E]` represents either a successful `T` or an error `E`. A `try`
expression unwraps success and propagates failure to the surrounding function.
This makes failure explicit in a function's return type rather than relying on
an implicit exception channel.

```sigil
fn parse_count(text: string) -> Result[int32, string]:
    # Illustrative design; see the proposal for constructors and matching.
    return Ok(1)

fn main() -> Result[int32, string]:
    let count = try parse_count('1')
    return Ok(count)
```

The current corpus program covers the supported subset and runs end to end;
the broader design remains partial: [`17-result-and-try.sl`](../../examples/03-advanced/17-result-and-try.sl).

[Previous: Protocols](02-protocols.md) | [Advanced](README.md) | Next: [Junctions](04-junctions.md)
