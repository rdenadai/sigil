---
sep: 023
status: accepted
proposed: 2026-09-11
approved: 2026-10-08
implemented:
superseded-by:
---
# Async and Await

> **Status:** accepted design; async syntax and Task runtime remain reserved.

## Overview

An async function describes a cold computation. `await` suspends its caller
without blocking the executor thread; `spawn` schedules work independently.
The executor and asynchronous I/O APIs belong to SEP-040. `yield` and
`yield from` describe single-pass generators in SEP-041, not Tasks.

## Syntax

`async` precedes a function or method declaration. Its declared return type is
the eventual result `T`; a call produces a cold `Task[T]`. `await task` is an
expression valid only inside `async fn`:

```sigil
from std.io import sleep, IoError

async fn pause() -> Result[None, IoError]:
    return await sleep(10)

async fn main() -> Result[None, IoError]:
    let first: Task[Result[None, IoError]] = spawn(pause())
    let second: Task[Result[None, IoError]] = spawn(pause())
    try await first
    try await second
    return Ok(None)
```

`Task[T]` is a compiler-owned generic type, like `Iterator[T]`: it can be
annotated, stored, returned, and captured, but has no public constructor.
`Task`, `IoError`, and `NetError` are type names, not keywords. `spawn(task)`
and `cancel(task)` are ordinary lowercase global builtins, not keywords.
`std.io` and `std.net` are explicitly imported builtin modules (SEP-040).

| Category | Public spelling | Ownership |
|---|---|---|
| Lexer keywords | `async`, `await` | This SEP uses existing reserved tokens. |
| Global builtin functions | `spawn`, `cancel` | New prelude functions, never keywords. |
| Compiler-owned generic type | `Task[T]` | A semantic type name, not a public constructor. |
| Typed effect suffix | `& {Effect}` | SEP-022; may decorate a Task or Callable. |
| Compiler-owned effect | `Blocking` | SEP-022; inferred from `input()`, not a keyword or performable effect. |
| Builtin modules | `std.io`, `std.net` | SEP-040; both require explicit import. |
| Generator keyword | `yield` | SEP-041, separate from Tasks. |

An `async fn fetch() -> T & {E}` produces `Task[T] & {E}` when called. The
effect set is part of the Task type, remains visible through assignments and
parameters, and is checked when the Task is scheduled or awaited. Functions
that return an effectful Task without performing its effects use parentheses:
`fn make() -> (Task[T] & {E})`. Without parentheses,
`fn make() -> Task[T] & {E}` attributes `E` to the factory function itself.
This distinction and `Callable[P, R] & {E}` are owned by SEP-022.

## Scheduling and result semantics

Calling `async fn` creates a cold Task without executing its body. `spawn`
queues the Task for execution and returns the same handle; a second `spawn` is
idempotent. `spawn(task: Task[T] & {E}) -> (Task[T] & {E}) & {E}` checks `E` at
the scheduling site and preserves `E` on the returned Task, including when
`spawn` is called again. `await` queues a cold Task if necessary, suspends the
awaiting Task, and produces `T` when the target completes. It does not
implicitly wrap `T` in `Option` or `Result`: domain failures are values such
as `Task[Result[T, IoError]]`. A Task runs once. Multiple awaiters may share
its completed result according to ordinary Sigil alias/retain rules; managed
payloads stay alive while the Task or any awaiter owns them. `await` cannot be
used in a synchronous function.

Arguments, including defaults for omitted parameters, are evaluated when the
async function is called, before the cold Task is created. A default's effects
are checked at that call, not deferred to `spawn` or `await`: `input()` in an
omitted default is invalid inside async code even if the new Task is dropped
without running. Supplying the argument skips the default. Its immediate
effects remain visible through function aliases, imports, and `Callable`
values; only effects of the async body remain pending on the Task (SEP-022).

`cancel(task) -> None` is idempotent. Cancelling a Task abandons its work and
unwinds due cleanup; it never converts cancellation to `Err`. A Task cancelled
while being awaited cancels its awaiters. Cancelling one awaiter merely removes
that waiter: it does not cancel the shared target or other awaiters. I/O that
cannot be stopped at the OS level may finish internally, but its result is
discarded safely and cannot resume cancelled code. SEP-040 owns I/O shutdown
and reactor lifecycle. Async Task resumption is one-shot even though SEP-022
supports multi-shot user effect handlers: each `resume` creates a distinct
async branch whose own `await` wake-ups are one-shot. `spawn` requires an active
async executor, so it is invalid in a synchronous `fn main` with no async entry.
An async `handle` waits without blocking the executor thread for children
spawned under it; its effect handlers remain valid until those children
complete or are cancelled, including children spawned during due cleanup.
Normal exit joins until both cleanup and children finish; `abort` or cancellation
of the Task executing the handler cancels and joins children created during
cleanup before releasing handler frames. A Task carrying a
pending effect set cannot escape an active handler and continue running after
that handler has returned. Awaiting an effectful Task outside a compatible
handler is still a static error, even if the Task has completed and cached its
result; the type does not depend on runtime state.

`async fn main() -> None` starts the executor automatically. It may also
return `int32`, `Result[None, PipelineError]`, `Result[None, IoError]`, or
`Result[None, NetError]`, with the same process-facing success/error behavior
as synchronous `main`. An entry point must not silently leave spawned Tasks
running after it returns: the executor waits for children started by that
entry point, including pending I/O, before shutting down. Explicit cancellation
terminates a child through its normal cleanup path. A single `main` may be
synchronous or asynchronous, not both.

If `async main` is cancelled, including through an awaited Task's
cancelled state, the executor cancels and joins all remaining children started
under that entry point, including descendants. It waits for their cleanup and
outstanding native callbacks before shutting down, then exits nonzero.
Cancellation does not become an `Err` or a normal `main` return value.

A spawned child returning `Result[T, E]` still returns an ordinary value.
If nobody awaits or inspects that Task, its `Err` is not promoted to an error
of `async main` and does not change the process exit status. Waiting for the
child at shutdown guarantees cleanup, not result observation. Applications
must `await` and inspect each fallible child whose failure matters; dropping
an unobserved result releases any managed payload it owns.

`input()` remains a synchronous builtin and carries compiler-owned
`Blocking`. The analyzer rejects `input()` inside `async fn` directly and
through synchronous helpers, imports, callbacks, or `Callable` values whose
effective type includes `Blocking`. `std.io.read_line()` is its asynchronous
replacement. `print()` remains synchronous and may block on stdout; it is
explicitly allowed and not silently rewritten into an async operation. Other
unmodeled foreign blocking calls and CPU-bound loops without `await` can also
prevent Tasks from progressing; this contract guarantees cooperative I/O for
the `std.io`/`std.net` APIs, not preemption of arbitrary synchronous code.

## Status

The design is accepted but the parser and runtime do not yet implement it.
The canonical async example remains a strict parser xfail in
[`21-async-await.sl`](../examples/04-expert/21-async-await.sl). `yield` is
specified separately by SEP-041 and remains reserved. `spawn`, `cancel`,
`std.io`, `std.net`, `async main`, and its `IoError`/`NetError` process
boundaries remain unavailable. The synchronous `PipelineError` boundary
already works (SEP-018).

## Edge cases

- `await` requires an expression and is not a standalone declaration modifier.
- A synchronous function returning `Task[T]` is not automatically async.
- `await Task[T] & {E}` and `spawn(Task[T] & {E})` must respect `E` at the
  scheduling site; hiding the Task inside `Callable` does not erase its effects.
- A callable with inferred `Blocking` cannot be assigned to a pure
  `Callable[P, R]` or invoked from an async Task, even if `input()` is hidden
  behind multiple synchronous helpers.
- `yield` in `async fn` is outside this contract. Generators return
  `Iterator[T]` and follow SEP-041.
- A Task that nobody awaits or spawns remains cold; dropping it releases its
  captured values without running its body.
- An `Err` from a spawned but unobserved Task is ordinary data, not an
  implicit unhandled exception or process failure.

## See also

- [Functions](007-functions.md)
- [Primitive types](003-primitive-types.md)
- [Control flow](006-control-flow.md)
- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Algebraic Effects](022-effects.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Generators and Yield](041-generators-and-yield.md)
