---
sep: 114
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Task-Local Asynchronous Locks

> **Status:** proposed. Answers [#743](https://git.rdenadai.dev/rdenadai/sigil/issues/743).

## Motivation

Two tasks in the same executor may need to serialize access across an
`await`. For example, a task could read and update a session using a single
connection that supports one outstanding transaction. A worker isolated under
[SEP-045](045-workers-and-isolates.md) solves a different problem. A channel-backed
coordinator can order transactions, but gives the coordinator responsibility
for designing the request and response lifetime.

## Proposed interface

Prototype one scoped operation in `std.concurrent.sync`.

- `sync.lock() -> Lock` creates a lock tied to the current executor.
- `sync.with_lock[T](lock: Lock, work: Callable[Task[T]]) -> Task[Result[T, LockError]]`
  waits without blocking the executor, runs `work` once with exclusive access,
  and releases the lock when the task settles.
- Business errors remain part of `T`. For `T = Result[Value, ServiceError]`,
  the outer error describes acquiring or using the synchronization scope.
  This proposal does not flatten the two results.

```sigil
import std.concurrent.sync as sync
import std.chrono.time as time

async fn wait_while_holding_lock() -> None:
    await time.sleep(time.milliseconds(1))

async fn operation() -> Result[None, sync.LockError]:
    let gate = sync.lock()
    return await sync.with_lock(gate, wait_while_holding_lock)
```

## Semantics

Notify eligible waiters in registration order. Publish the fairness contract
only after a prototype verifies withdrawal of cancelled waiters and handoff
while another task is becoming ready. A waiter cancelled before acquisition
never runs the callback. Once a task owns the scope, cancellation must await
the callback's cleanup before handing the lock to another waiter. Release on
success and on ordinary error paths. Process-ending traps follow the executor's
existing rules.

The lock is non-reentrant. Detect attempts to reacquire from its owning
scope, including direct nested work, and report a typed error. If reliable
scope identity cannot be implemented with the current Task model, the design
must be narrowed or revised before approval. Tasks that can outlive the scope
cannot use its exclusivity; document this or reject such unstructured work in
the prototype. Coordinate with [SEP-093](093-groups-of-tasks.md) on child
lifetime and cancellation order.

The handle and protected state stay in one executor. This interface gives no
new permission to send closures, arbitrary captured state or locks between
workers. Raw acquire/release pairs, cross-worker atomics and condition
variables remain separate proposals.

## Validation

Demonstrate a real resource use case with a cancellation test, then compare it
with a channel-backed coordinator using the same work. Check that timers and
unrelated tasks progress under contention. Test cancellation while waiting and
holding, handoff after callback failure, reentry, and cleanup when a waiter is
dropped. Measure general overhead and fairness separately before approving a
public lock.
