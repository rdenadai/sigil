---
sep: 023
status: accepted
proposed: 2026-09-11
approved: 2026-10-08
implemented:
superseded-by:
---
# Async and Await

> **Status:** accepted design; the front end checks async code, the Task runtime is pending.

## Overview

An async function describes a cold computation. `await` suspends its caller
without blocking the executor thread; `spawn` schedules work independently.
The executor and asynchronous I/O APIs belong to SEP-040. `yield` and
`yield from` describe single-pass generators in SEP-041, not Tasks.

## Syntax

`async` precedes a function or method declaration: top-level, local, method,
protocol requirement, exported, or decorated. Its declared return type is the
eventual result `T`; a call produces a cold `Task[T]`. `await task` is an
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

`await` has exactly the precedence of `try`: it is a prefix form whose operand
is a whole expression, so `try await t` and `await t + 1` read as
`try (await t)` and `await (t + 1)`. Parenthesize to await only part of an
expression: `(await t) + 1`. There are no async lambdas; `async lambda` is a
syntax error. Write a local `async fn` instead.

`Task[T]` is a compiler-owned generic type, like `Iterator[T]`: it can be
annotated, stored in collections, returned, passed, and captured, but has no
public constructor. Task values have no `==`, cannot be printed or
interpolated, and are not hashable, so they cannot be map keys or set
elements. The ban follows a Task through record fields, collections and
generic arguments. A record that holds a Task cannot be converted to a protocol
or row value (`E0300`), because those values compare and hash the record they
hold ([SEP-030](030-row-polymorphism.md)). `Task`, `IoError`, and `NetError` are type names, not keywords.
`spawn(task)` and `cancel(task)` are ordinary lowercase global builtins, not
keywords. `std.io` and `std.net` are explicitly imported standard modules
(SEP-042, SEP-040).

| Category | Public spelling | Ownership |
|---|---|---|
| Lexer keywords | `async`, `await` | This SEP uses existing reserved tokens. |
| Global builtin functions | `spawn`, `cancel` | New prelude functions, never keywords. |
| Compiler-owned generic type | `Task[T]` | A semantic type name, not a public constructor. |
| Compiler-owned effect | `Blocking` | SEP-022; inferred from `input()`, not a keyword or performable effect. |
| Standard modules | `std.io`, `std.net` | SEP-040; both require explicit import. |
| Generator keyword | `yield` | SEP-041, separate from Tasks. |

`async fn f() -> T` and `fn f() -> Task[T]` have the same type. They are
interchangeable for `Callable` values, overrides, protocol witnesses, and
decorators: an `async fn` may override or witness a `fn -> Task[T]`
requirement and the reverse, and a decorator receives and may return a
`Callable[..., Task[T]]`. A synchronous function returning `Task[T]` is not
itself async: it cannot use `await` or `spawn` in its body. A constructor
`new` cannot be async.

## Effects across Task boundaries

In this version an async function and a Task carry no user effect set. The
parser reads `async fn f() -> T & {E}` and `Task[T] & {E}`, and the analyzer
rejects both when the set is non-empty. An async body may still use `handle`
and `perform` when every performed effect is discharged inside that body; an
unhandled effect in an async body is an error. A synchronous factory
`fn make() -> Task[T] & {E}` performs `E` when it runs, before the Task
exists; its Task is pure.

A Task spawned while a handle `H` is active belongs to `H`'s scope. The scope
is dynamic: it follows the handler that is active when `spawn` runs, not the
lexical position of the `async fn`. Every `handle` in async code joins the
Tasks spawned in its scope before it returns.

## Scheduling and result semantics

Calling `async fn` creates a cold Task without executing its body. `spawn`
queues the Task for execution and returns the same handle; a second `spawn` is
idempotent. `await` queues a cold Task if necessary, suspends the awaiting
Task, and produces `T` when the target completes. It does not implicitly wrap
`T` in `Option` or `Result`: domain failures are values such as
`Task[Result[T, IoError]]`. A Task runs once. Multiple awaiters may share its
completed result according to ordinary Sigil alias/retain rules; managed
payloads stay alive while the Task or any awaiter owns them. `await` cannot be
used in a synchronous function or a lambda, and cannot appear in a `finally`
block. `spawn` is valid only lexically inside an `async fn` (or an async test
block); a synchronous helper cannot spawn. `spawn` inside `finally` is allowed.
`cancel` is valid anywhere.

A cold Task discarded as an expression statement is error `E0309`: calling an
async function only to drop its Task never runs the body, which is almost
always a mistake. `await` it, `spawn` it, or discard it explicitly with
`let _ = f()`. A `spawn(...)` statement is not a discard: the Task is already
scheduled.

Arguments, including defaults for omitted parameters, are evaluated when the
async function is called, before the cold Task is created. A default's effects
are checked at that call, not deferred to `spawn` or `await`: `input()` in an
omitted default is invalid inside async code even if the new Task is dropped
without running. Supplying the argument skips the default. Its immediate
effects remain visible through function aliases, imports, and `Callable`
values.

## Cancellation

`cancel(task) -> None` is idempotent. Cancellation is delivered only at
suspension points: the cancelled Task stops at its next `await`, then unwinds
due cleanup. If the Task completes before it reaches a suspension point, the
result is kept. `cancel` on a completed Task is a no-op and the result stays.
Cancellation never becomes an `Err`. A Task cancelled while being awaited
cancels its awaiters. Cancelling one awaiter merely removes that waiter: it
does not cancel the shared target or other awaiters. I/O that cannot be
stopped at the OS level may finish internally, but its result is discarded
safely and cannot resume cancelled code. SEP-040 owns I/O shutdown and reactor
lifecycle.

Only `async main` and `handle` scopes join children. Cancelling a Task does
not cancel children it spawned outside a `handle`; those children belong to
the nearest enclosing `handle` scope, or to `async main`. An async `handle`
waits without blocking the executor thread for children spawned under it; its
effect handlers remain valid until those children complete or are cancelled,
including children spawned during due cleanup. Normal exit joins until both
cleanup and children finish; `abort` or cancellation of the Task executing the
handler cancels and joins children created during cleanup before releasing
handler frames.

If every Task is waiting and nothing can wake one, the runtime aborts with
`deadlock: all tasks are waiting` and a nonzero exit status.

## Async main

`async fn main() -> None` starts the executor automatically. It may also
return `int32`, `Result[None, PipelineError]`, `Result[None, IoError]`, or
`Result[None, NetError]`, with the same process-facing success/error behavior
as synchronous `main`. `IoError` and `NetError` must be the records exported
by `std.io` and `std.net`: the analyzer matches them by standard-module
nominal identity, so a local record named `IoError` does not qualify. An
entry point must not silently leave spawned Tasks running after it returns:
the executor waits for children started by that entry point, including
pending I/O, before shutting down. A single `main` may be synchronous or
asynchronous, not both.

If `async main` is cancelled, including through an awaited Task's cancelled
state, the executor cancels and joins all remaining children started under
that entry point, including descendants. It waits for their cleanup and
outstanding native callbacks before shutting down, then exits nonzero.
Cancellation does not become an `Err` or a normal `main` return value.

A spawned child returning `Result[T, E]` still returns an ordinary value.
If nobody awaits or inspects that Task, its `Err` is not promoted to an error
of `async main` and does not change the process exit status. Waiting for the
child at shutdown guarantees cleanup, not result observation. Applications
must `await` and inspect each fallible child whose failure matters; dropping
an unobserved result releases any managed payload it owns.

A `test` block may use `await` and `spawn`. Such a test is async: the test
runner runs it under the executor like `async main` (SEP-037).

## Blocking

`input()` remains a synchronous builtin and carries compiler-owned
`Blocking`. The analyzer rejects `input()` inside `async fn` directly and
through synchronous helpers, imports, callbacks, or `Callable` values whose
effective type includes `Blocking`. `std.io.read_line()` is its asynchronous
replacement. A synchronous local function or lambda declared inside an async
body may use `input()`, but calling it from the async body is rejected.
`print()` remains synchronous and may block on stdout; it is explicitly
allowed and not silently rewritten into an async operation. Other unmodeled
foreign blocking calls and CPU-bound loops without `await` can also prevent
Tasks from progressing; this contract guarantees cooperative I/O for the
`std.io`/`std.net` APIs, not preemption of arbitrary synchronous code.

## Runtime model

Tasks are stackful. Each Task owns one C stack (reserved with `mmap` plus a
guard page, 1 MiB reserved and committed lazily, not configurable). The
runtime in `src/runtime/` switches contexts on x86-64 SysV and aarch64;
Windows Fibers come later. Context switches carry the ASan fiber annotations
(`__sanitizer_start_switch_fiber` / `__sanitizer_finish_switch_fiber`).
`await` is a runtime call. Existing CPS effect handling runs unchanged inside
a Task. The Task ABI is internal and unstable: it is never exposed through
FFI.

Async Task resumption is one-shot even though SEP-022 supports multi-shot
user effect handlers: each `resume` creates a distinct async branch whose own
`await` wake-ups are one-shot.

## Status

The front end is implemented. The parser reads `async fn`, `await`, and
`Task[T] & {E}`; the analyzer applies every typing rule above, including
`E0309`, the `Blocking` checks, and the `async main` return types.
`sigilc --check` accepts valid async programs, and
[`21a-async-tasks.sl`](../examples/04-expert/21a-async-tasks.sl) covers the
front end. Code generation is not implemented: compiling a module that uses
async code stops with "async code generation is not implemented yet
(SEP-023)", so that example is a strict codegen xfail. The Task runtime,
`std.io`, and `std.net` come with SEP-040. The canonical
[`21-async-await.sl`](../examples/04-expert/21-async-await.sl) imports
`std.io` and stays a strict semantic xfail until that module exists. Async
test blocks are recorded by the analyzer but cannot run yet. `yield` is
specified separately by SEP-041.

These runtime parts wait for async code generation and the Task runtime:

- stackful Tasks with one guarded C stack each, the context switch, and its
  ASan fiber annotations (Runtime model);
- dynamic handle scopes for spawned Tasks, and the rule that only
  `async main` and `handle` join children;
- `cancel` on a completed Task as a no-op, and delivery of cancellation only
  at the next `await`;
- the `deadlock: all tasks are waiting` abort;
- the internal Task ABI, which is never exposed through FFI.

## Edge cases

- `await` requires an expression and is not a standalone declaration modifier.
- A synchronous function returning `Task[T]` is not automatically async.
- A callable with inferred `Blocking` cannot be assigned to a pure
  `Callable[P, R]` or invoked from an async Task, even if `input()` is hidden
  behind multiple synchronous helpers.
- `yield` in `async fn` is outside this contract. Generators return
  `Iterator[T]` and follow SEP-041.
- A Task that nobody awaits or spawns remains cold; dropping it releases its
  captured values without running its body.
- An `Err` from a spawned but unobserved Task is ordinary data, not an
  implicit unhandled exception or process failure.

## Resolved questions

- Task lowering: stackful Tasks, not a CPS transform (see Runtime model).
- Effects on Tasks: none in this version; `& {E}` on an async fn or a Task
  type is parsed and rejected.
- Child ownership: dynamic, by the active `handle`; only `async main` and
  `handle` join children.
- `await` in `finally`: rejected. `spawn` in `finally`: allowed.
- Discarded cold Task statement: error `E0309`.

## See also

- [Functions](007-functions.md)
- [Primitive types](003-primitive-types.md)
- [Control flow](006-control-flow.md)
- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Algebraic Effects](022-effects.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Generators and Yield](041-generators-and-yield.md)
- [Standard Library Modules](042-standard-library-modules.md)
