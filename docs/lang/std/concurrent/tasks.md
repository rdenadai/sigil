# `std.concurrent.tasks`: Groups of Tasks

**Status: implemented.**

A [Task](../../04-expert/02-async.md) that ends, or that is cancelled, leaves the Tasks that it
spawned behind, and they go on. A group ends together with all of them.

```sigil
import std.concurrent.tasks as tasks

async fn page(user: int64) -> Result[string, Error]:
    let profile = spawn(load_profile(user))
    let rights = spawn(load_rights(user))
    let name = try await profile        # Err: `rights` is cancelled
    let level = try await rights
    return Ok(`{name}: {level}`)

async fn answer(user: int64) -> Result[string, Error]:
    return await tasks.group(page(user))
```

Run [`21n-task-groups.sl`](../../../examples/04-expert/21n-task-groups.sl) for a complete program.

## `group`

```text
async fn group[T](work: Task[T]) -> T
```

`group` gives the result of `work`, when `work` and all the Tasks started under it have ended.
After it, nothing that the work started still runs.

| What happens | The other Tasks of the group |
|---|---|
| `work` gives a value | the group waits for them |
| `work` gives an `Err` | are cancelled, and the group waits for their `finally` blocks |
| the group is cancelled | the same, and `work` too |
| another Task gives an `Err` | go on: it is a value, and the group does not look at it |

- A Task belongs to the group when `work`, or another Task of the group, starts it, with `spawn`
  or with `await`. One that was started elsewhere does not, also when the group awaits it.
- Await each Task whose failure matters. The group does not tell you about the others.
- Groups can be inside groups. A Task belongs to the innermost one, or to the innermost
  [`handle`](../../04-expert/01-effects.md).
- A Task that the group cancelled has no result. Who awaits its handle later is cancelled too, as
  with [`cancel`](../../04-expert/02-async.md#cancel-a-task).
- Work that computes without an `await` cannot be stopped, and [workers](worker.md) are not part
  of a group.

Without a group, `spawn` starts work that goes on when its caller has ended. Use that for work
that must finish, and start it outside of the group.

## A limit for the whole group

```sigil
match await time.timeout(tasks.group(page(user)), time.seconds(5)):
    Ok(done) => print(done)
    Err(error) => print(error.message)       # after 5s, nothing of the page still runs
```

Give [`timeout`](../chrono/time.md#time-limits-timeout) the group itself. For a function that awaits a group
somewhere inside, the limit cancels the group too, but `timeout` can return before the cleanup has
ended.

## Work that runs already

Give `group` a call, as in the examples. A Task that was spawned before is awaited, and cancelled
with the group, but the Tasks that it starts belong to where it began.

[Standard library](../README.md)

Designed in: [SEP-093: Groups of Tasks](../../../proposals/093-groups-of-tasks.md).
