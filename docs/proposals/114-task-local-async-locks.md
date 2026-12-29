---
sep: 114
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [concurrency]
depends-on: [040, 068, 093]
related: [045, 061]
---

# Synchronization Within an Executor

> **Status:** accepted. Answers [#743](https://git.rdenadai.dev/rdenadai/sigil/issues/743).

## Motivation

Two tasks in the same executor may need to serialize access across an
`await`. For example, a task could read and update a session using a single
connection that supports one outstanding transaction. A worker isolated under
[SEP-045](045-workers-and-isolates.md) solves a different problem. A channel-backed
coordinator can order transactions, but gives the coordinator responsibility
for designing the request and response lifetime.

A lock covers one owner. Other tasks need different coordination. A pool
admits a fixed number of users, a service signals readiness to many observers
and a simulation advances only when every participant reaches a checkpoint.
All must let unrelated Tasks progress on the same executor.

## Proposed interfaces

Add `std.concurrent.sync`. All handles belong to the current executor.
Constructors are immediate. Positive counts must fit the implementation's
checked counter range. Invalid counts return `InvalidCount` before allocating.

| Constructor | Return type | Purpose |
|---|---|---|
| `lock()` | `Lock` | One exclusive owner |
| `rw_lock()` | `RwLock` | Several readers or one writer |
| `semaphore(permits: int64)` | `Result[Semaphore, SyncError]` | At most the supplied number of owners |
| `event()` | `Event` | Initially unset manual-reset signal |
| `condition(lock: Lock)` | `Condition` | Associate a wait queue with one exclusive lock |
| `barrier(parties: int64)` | `Result[Barrier, SyncError]` | Reusable rendezvous of a fixed size |

### Scoped access

Each function takes a zero-argument `work: Callable[Task[T]]` and
returns `Task[Result[T, SyncError]]`.

- `with_lock(gate: Lock, work)` grants exclusive access.
- `read(gate: RwLock, work)` admits one reader.
- `write(gate: RwLock, work)` admits one writer.
- `with_permit(pool: Semaphore, work)` consumes exactly one permit for
  the callback's lifetime.

Invoke the callback exactly once after successful acquisition. A callback
must create fresh work inside the scope. Passing an already running Task
would start the operation too early. If `T` is `Result[Value, ServiceError]`,
the caller receives a nested result. Only the outer error belongs to
synchronization. Release on ordinary return, business error and cancellation
after cleanup. Process-ending traps retain the executor's normal behavior.

### Signalling

Each handle has `wait() -> Task[Result[None, SyncError]]` where applicable.

- `Event.wait()` completes immediately while set. `set()` wakes all
  registered waiters and stays set. `clear()` affects future waits only.
  Both immediate operations return `Result[None, SyncError]` and are
  idempotent. Repeated sets do not count messages.
- `Condition.wait()` requires ownership of its associated lock. Register
  and release that lock atomically. On wake, reacquire before returning
  to the callback. `notify()` selects one waiter in order. `notify_all()`
  selects all current waiters. Both require ownership and immediately
  return `Result[None, SyncError]`. Notifications are never saved. Always
  recheck the shared predicate under the lock after waking.
- `Barrier.wait()` joins the current generation. The last arrival opens
  it and starts the next generation. With one participant the operation
  completes immediately. Withdrawal before opening breaks that generation
  and gives remaining participants `BrokenBarrier`. New arrivals use a
  fresh generation. A cancellation after opening cannot revoke peer success.

## Complete examples

Two sessions share a single connection. The second registered session waits
while the first callback sleeps. Each prints a complete pair of lines.

```sigil
import std.concurrent.sync as sync
import std.chrono.time as time

async fn transaction() -> None:
    print('begin')
    await time.sleep(time.milliseconds(1))
    print('end')

async fn main():
    let gate = sync.lock()
    let first = spawn(sync.with_lock(gate, transaction))
    let second = spawn(sync.with_lock(gate, transaction))
    print(await first)
    print(await second)
```

An event also works when the signal precedes registration. The second
wait uses a separate deadline after clearing the event.

```sigil
import std.concurrent.sync as sync
import std.chrono.time as time

async fn main() -> Result[None, Error]:
    try await wait_for_signal()
    return Ok(None)

async fn wait_for_signal() -> Result[None, sync.SyncError]:
    let ready = sync.event()
    try ready.set()
    try await ready.wait()
    try ready.clear()
    return match await time.timeout(ready.wait(), time.milliseconds(10)):
        Ok(Ok(_)) => report('signalled')
        Ok(Err(problem)) => Err(problem)
        Err(_) => report('timeout')  # no second signal

fn report(message: string) -> Result[None, sync.SyncError]:
    print(message)
    return Ok(None)
```

After `await`, the value is `Result[Result[None, sync.SyncError], TimeoutError]`.
The outer success says that the wait completed before its deadline. Only
the inner success means the event was signalled. A failed wait propagates
its original `SyncError`. The example prints `timeout` because no task sets
the event a second time. This follows [SEP-068](068-time-limits.md).

## Semantics and errors

Queue waiters in registration order. Grant a contiguous prefix of readers
together, stopping at the first writer. A later reader cannot bypass that
writer. A semaphore grants in order while permits remain. Scheduling order
after wakeup is the executor's responsibility.

Use `SyncError` with a message and a reason per [SEP-061](061-errors-of-the-standard-library.md).
Beyond `InvalidCount` and `BrokenBarrier`, report `NotOwner` on condition
misuse, `WrongExecutor` for a foreign handle and `Reentrant` for recursive
entry on the same scoped primitive. This includes read-to-write upgrades,
nested reads and requesting a second permit from the same scope. Use
separate tasks for independent permits. The library cannot detect all cycles
involving different locks. Acquire multiple resources in a consistent order.

On cancellation before grant, remove the waiter without running its callback.
If a grant is reserved but work has yet to start, return it once and wake the
next eligible waiter. During execution, cancel and join scoped work before
handoff under [SEP-093](093-groups-of-tasks.md). A cancelled condition
wait must reacquire its lock before callback cleanup. This can delay
[timeouts](068-time-limits.md). Ensure a cancelled handoff cannot lose a
notification owed to another eligible waiter. Cancellation follows normal
Task rules and cannot be caught as an ordinary synchronization error.

## Implementation notes

Track a scope identity across suspension and structured children. Forbid
escaped work from retaining ownership. A child cannot independently release
a parent's lock or wait on its condition. Reject unstructured escapes where
the compiler can identify them. Require prototype evidence of reliable scope
identity and cleanup before stabilizing this API.

Keep queue policy and typed outcomes in Sigil. Use executor hooks for
atomic registration, cancellation and notification without yielding in
the middle of a state transition. Use a removable waiter node per request,
with one transition from queued to granted or withdrawn. Keep handles live
through pending waits. Unlink nodes on cancellation and break references
on completion. No new platform library is required.

## Decisions and alternatives considered

Provide six executor-local primitives and scoped ownership. Raw release calls
would permit double releases on error paths. Channels remain useful for
passing data. Neither locks nor permits grant permission to move captured
data across workers. Thread synchronization and interprocess synchronization
require separate proposals covering memory visibility, ownership and failure
recovery under [SEP-045](045-workers-and-isolates.md).

## Performance and validation

Target O(1) insertion, withdrawal and single grant, O(k) for waking k
waiters and O(active owners + waiters) storage. Measure uncontended cost,
throughput, peak RSS, longest wait and unrelated timer delay under contention.
Compare the same transaction with a channel coordinator in normal and
optimized builds. Use deterministic executor traces for fairness.

Test cancellation before registration, during grant, inside the callback
and while reacquiring a condition. Check business errors, nested children,
reentry, mixed readers and writers, permit conservation, repeated set/clear,
notification with no waiters, barrier reuse after withdrawal and executor
shutdown. Exercise all three branches of the deadline example. A failed
wait must print neither success nor timeout. Require sanitizer runs showing no leaked waiters or stale wakeups.

## Revision history

### Update — 2026-12-28

- Expanded executor-local synchronization to six primitives with scoped cleanup.
- Fixed the deadline example to propagate an inner wait failure instead of reporting a
  successful signal.
- Indexed the proposal under `concurrency` and recorded prerequisites for
  implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Recorded design approval for [PR #751](https://git.rdenadai.dev/rdenadai/sigil/pulls/751).
  Implementation and validation are pending.
