# Async, Await, and Yield

**Status: reserved.** See [SEP-023](../../proposals/023-async-await-yield.md).

The async design makes suspension explicit. `async` declares a computation that
can suspend, `await` waits for another computation, and `yield` produces values
from a resumable sequence.

```sigil
# Proposed shape:
async fn fetch_value() -> int32:
    return await read_value()
```

The syntax is not currently accepted. See
[`21-async-await-yield.sl`](../../examples/04-expert/21-async-await-yield.sl).

[Previous: Effects](01-effects.md) | [Expert](README.md) | Next: [Regions](03-regions.md)
