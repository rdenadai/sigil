# Async and Await

**Availability: reserved.** [SEP-023](../../proposals/023-async-await.md)
defines the accepted language design. The concurrent executor and I/O APIs
are proposed in [SEP-040](../../proposals/040-concurrent-executor-and-async-io.md).
None of these forms currently run in the compiler.

An `async fn` call returns a cold `Task[T]`: its body starts when the Task is
awaited or passed to builtin `spawn`. `await Task[T]` yields `T` without
blocking the one thread that runs Sigil Tasks. `cancel(task)` stops the Task's
work; cancellation propagates to its awaiters without wrapping the result in
another `Result`. Failures of domain operations remain explicit in
`Task[Result[T, E]]`. User-declared effects remain visible on cold Tasks as
`Task[T] & {E}`. An `Err` from a spawned child that is never awaited remains
unobserved data; `async main` waits for cleanup but does not fail implicitly.

```sigil
from std.io import sleep, IoError

async fn main() -> Result[None, IoError]:
    let wait = spawn(sleep(10))
    try await wait
    return Ok(None)
```

`Task` and `spawn`/`cancel` are not keywords; `async`/`await` already are
reserved. `input()` carries the compiler-owned `Blocking` effect, propagated
through helpers and callables, and is rejected in async functions even when
called indirectly. `print()` stays synchronous and may block. The `std.io` and
`std.net` module signatures live
in SEP-040. See the strict-xfail async example
[`21-async-await.sl`](../../examples/04-expert/21-async-await.sl).
Synchronous `yield` belongs to [SEP-041](../../proposals/041-generators-and-yield.md).

[Previous: Effects](01-effects.md) | [Expert](README.md) | Next: [Regions](03-regions.md)
