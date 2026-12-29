---
sep: 093
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [concurrency]
depends-on: [040]
related: [068, 069]
---
# Groups of Tasks

> **Status:** implemented

**Guide:** [`std.concurrent.tasks`](../lang/std/concurrent/tasks.md). **Example:** [`21n-task-groups.sl`](../examples/04-expert/21n-task-groups.sl).

## Motivation

A Task that is cancelled leaves behind the Tasks that it started. They belong to `async main`
or to the `handle` around them ([SEP-023](023-async-await.md#cancellation)):

```sigil
import std.chrono.time as time

async fn child() -> None:
    await time.sleep(time.milliseconds(300))
    print('child still ran')

async fn request() -> None:
    spawn(child())
    await time.sleep(time.seconds(2))

async fn main():
    match await time.timeout(request(), time.milliseconds(50)):
        Ok(_) => print('done')
        Err(_) => print('request cancelled')
```

This prints `request cancelled` and then `child still ran`. In a server that runs for months, each
request that passes its limit can leave work that nobody wants. A program can only prevent it when
it keeps each handle and cancels each one in a `finally`.

## Proposal

One function in a new module, `std.concurrent.tasks`:

```sigil
import std.concurrent.tasks as tasks
import std.chrono.time as time

async fn page(user: int64) -> Result[string, Error]:
    let profile = spawn(load_profile(user))
    let rights = spawn(load_rights(user))
    let name = try await profile        # Err: `rights` is cancelled
    let level = try await rights
    return Ok(`{name}: {level}`)

async fn answer(user: int64) -> Result[string, Error]:
    return await tasks.group(page(user))
```

```text
async fn group[T](work: Task[T]) -> T
```

`group` gives the result of `work` when `work` and all the Tasks started under it have ended. After
it, nothing that the work started still runs.

- A Task belongs to the group when `work`, or another Task of the group, starts it, with `spawn` or
  with `await`. A Task that was started elsewhere does not, also when the group awaits it.
- **`work` ends with a value:** the group waits for the others.
- **`work` ends with an `Err`:** the group cancels the others and waits for their cleanup.
- **The group is cancelled:** it cancels `work` and the others and waits for their cleanup. The
  other Tasks that await something shared with the group go on.
- An `Err` of another Task of the group stays a value, as everywhere. It neither ends the group nor
  changes its result: await each Task whose failure matters.
- Groups nest, and a `handle` inside a group is a scope of its own, as today. A Task belongs to the
  innermost of them.
- The handle of a Task of the group can leave it. The Task has ended by then, so it only gives its
  result. If the group cancelled it, who awaits it is cancelled too, as everywhere.
- Cleanup that starts a Task when the group is cancelled already gets one that never runs.
- As with `cancel`, code that computes without an `await` cannot be stopped.

Outside a group nothing changes: `spawn` in an ordinary function still starts work that goes on
when its caller is cancelled.

### A limit for all of it

A limit needs nothing new. `timeout` cancels the group, and the group cancels its Tasks:

```sigil
match await time.timeout(tasks.group(page(user)), time.seconds(5)):
    Ok(done) => ...
    Err(error) => ...        # after 5s, nothing of the page still runs
```

The limit is for the whole work and does not start again with each step. With a limit inside
another one, the shorter one wins ([SEP-068](068-time-limits.md)).

Give `timeout` the group itself. For a function that awaits a group somewhere inside, the group is
cancelled at the limit too, but `timeout` can return before the cleanup of the group has ended,
because a cancelled Task does not wait for the one that it awaited
([SEP-023](023-async-await.md#cancellation)).

### Work already started

Give `group` a call, as for `timeout`. A Task that runs already is awaited, and cancelled with the
group, but the Tasks that it starts belong to the scope where it began. A group that is cancelled
before it runs has not seen its work yet, and leaves such a Task alone.

## Implementation notes

- The runtime has these scopes for `handle` and `async main`: `sigil_task_scope_open` and
  `sigil_task_scope_close(scope, cancel_children)`. `group` is Sigil code around one native, as
  `timeout` is: `sigil_task_run_group` opens a scope in the Task of the group, waits for the work
  there, and closes the scope. An `await` of the work then gives the result. A program without
  groups pays nothing.
- The compiler tells the native if `T` is a `Result`. The native then looks at the tag of the
  result to choose `cancel_children`.
- Tests: children of children; an error, a cancel, and a limit while children wait for sockets,
  timers, and child processes; a Task shared with the outside; cleanup that starts Tasks; groups in a
  `handle` and the other way round; 10,000 groups; all under ASan.

## Alternatives considered

- **A block, `taskgroup:`.** New syntax for what a function does, and it raises questions that a
  function does not have, such as `return` and `break` from inside it.
- **Every Task cancels what it started.** No new name, but then no function could start work that
  outlives its caller, and `spawn` would change for every program.
- **`timeout` always makes a group.** Shorter, but a result would wait for the Tasks behind it, such
  as a line of a log, and those would be cancelled at the limit.
- **The server of `std.network.http` makes a group for each request.** An answer would wait for the work that
  a handler starts to run after it. A handler that wants a group writes it.
- **A context argument**, as in Go. Each signature would carry it.
- **The first `Err` of any Task ends the group.** `group` would need one type for all the errors, and
  a rule for two at once.

## Decisions

| Question | Decision |
|---|---|
| A function, or a block `taskgroup:`? | the function |
| When `work` gives an `Err`: cancel the other Tasks, or wait for them? | cancel them |
| The name: `tasks.group`, in a new module `std.concurrent.tasks`? | yes |

## Not included

- Workers ([SEP-045](045-workers-and-isolates.md)): a worker has its own end and can be in a call of
  C that cannot be stopped.
- A number of Tasks that run at once.
- The reason of a cancellation.

## See also

- [SEP-023: Async and Await](023-async-await.md)
- [SEP-040: Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [SEP-068: Time Limits](068-time-limits.md)
- [SEP-069: Stopping a Service](069-stopping-a-service.md)

## Revision history

### Update — 2026-12-28

- Linked task groups to the executor, deadlines and shutdown. Moved the index entry
  after SEP-092.
