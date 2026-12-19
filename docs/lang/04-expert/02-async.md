# Async and Await

**Availability: partial.** [SEP-023](../../proposals/023-async-await.md)
defines the accepted language design. Async programs compile and run on a
single-threaded Task executor; Linux is the tested platform. The `std.io` and
`std.net` modules, and Windows support, come later with
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md).

An `async fn` call returns a cold `Task[T]`: its body starts when the Task is
awaited or passed to builtin `spawn`. `await` yields `T` without blocking the
one thread that runs Sigil Tasks. It binds like `try`, so write
`(await t) + 1` to await only `t`. `await` works only inside `async fn` and
never in `finally` or inside a `handle` expression; `spawn` works only inside
`async fn`; `cancel(task)` works anywhere. A cancelled Task stops at its next
`await` and runs its due `finally` blocks. Failures of domain operations remain explicit in
`Task[Result[T, E]]`. An `Err` from a spawned child that is never awaited
remains unobserved data; `async main` waits for cleanup but does not fail
implicitly.

```sigil
async fn square(value: int32) -> int32:
    return value * value

async fn main() -> None:
    let first = spawn(square(3))
    print(await first)
    let _ = square(4)
```

Calling an async function and dropping the Task as a statement is error
`E0309`, since the body would never run: await it, spawn it, or write
`let _ = ...`. `async fn f() -> T` has the same type as `fn f() -> Task[T]`,
so either form can override, witness, or be passed as the other. There are no
async lambdas. Task values can be stored and captured, but have no `==`, cannot
be printed, and cannot be map keys or set elements. A record that holds a Task
cannot become a protocol or row value, since those compare and hash the record
they hold. Async functions and Task types cannot declare effects; handle
effects inside the async body. A `handle` waits for the Tasks spawned inside
it before it returns. If every Task is waiting and none can wake, the program
aborts with `deadlock: all tasks are waiting`.

`Task` and `spawn`/`cancel` are not keywords; `async`/`await` are. `input()`
carries the compiler-owned `Blocking` effect, propagated through helpers and
callables, and is rejected in async functions even when called indirectly.
`print()` stays synchronous and may block. See
[`21a-async-tasks.sl`](../../examples/04-expert/21a-async-tasks.sl) and, for
I/O with `std.io`,
[`21-async-await.sl`](../../examples/04-expert/21-async-await.sl). Synchronous
`yield` belongs to [SEP-041](../../proposals/041-generators-and-yield.md).

[Previous: Effects](01-effects.md) | [Expert](README.md) | Next: [Regions](03-regions.md)
