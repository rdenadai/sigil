---
sep: 070
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [concurrency]
depends-on: [045]
related: [064, 082]
---

# Worker Pools

> **Status:** implemented. Answers #505 with one change to [SEP-045](045-workers-and-isolates.md).

**Guide:** [Workers](../lang/04-expert/16-workers.md#several-workers-for-one-queue). **Example:** [`21i-worker-pools.sl`](../examples/04-expert/21i-worker-pools.sl).

## Motivation

A request that resizes an image stops all other requests of its thread. The work belongs in a
worker, and starting a thread for each request does not end well. A program needs a few workers
that share a queue.

Before this SEP it could not have that. A channel had one receiver: when a second worker got it,
the first one lost it, and its `recv` failed with `Closed`. The program had to give each worker its
own channel, and guess who would be free first.

## Proposal

**Several workers may receive from one channel.** Each message goes to exactly one of them, the
first that is free. That is the whole change; a pool is then a loop:

```sigil
import std.concurrent.worker as worker
from std.concurrent.worker import Receiver, Sender, WorkerError

record Job:
    id: int64
    answer: Sender[int64]

async fn work(jobs: Receiver[Job]) -> Result[None, WorkerError]:
    loop:
        let job = try await worker.recv(jobs)
        if job is Job:
            try await worker.send(job.answer, resize(job.id))
        else:
            return Ok(None)                               # the channel is closed

async fn main() -> Result[None, WorkerError]:
    let (jobs, inbox) = try worker.channel[Job](16)
    for _ in 0..worker.cpu_count():
        let _ = try worker.spawn(work, inbox)

    let (answers, results) = try worker.channel[int64](16)
    for id in 0..100:
        let _ = spawn(worker.send(jobs, Job { id: id, answer: answers }))
    for _ in 0..100:
        print(try await worker.recv(results))
    worker.close(jobs)                                    # every worker ends
    return Ok(None)
```

What a pool needs is there already:

| Need | What gives it |
|---|---|
| a limit for the threads | the loop that starts them |
| a limit for the queue | the capacity of the channel; `send` waits when it is full |
| an answer for one job | a `Sender` in the job |
| a limit for the wait | `time.timeout` (#506) |
| the end | `close`; what is in the queue is still done |

### The new rule for `Receiver`

- Sending a `Receiver` gives the other worker one more, as with a `Sender`. The old one keeps
  working.
- A message goes to one receiver. Which one is not specified, but none waits while a message is
  there and it is the only one that is free.
- The messages of one sender leave the channel in their order. With several receivers they can be
  finished in another.
- `send` gives `Closed` when the last receiver in all workers is gone. The one that `main` keeps
  after it started the workers counts too.
- A message that a `recv` got and the program did not see goes back to its place in the queue, and
  another receiver may take it. This holds for a cancelled `recv`, for one that nobody awaited, and
  for the end of a worker by a trap.

Two kinds of older programs change. One relied on the error of the old receiver. The other gave its
only receiver to a worker, kept the variable, and relied on `Closed` when that worker ended: its
`send` now waits when the channel is full. The same holds for a pool whose workers have all failed.
To get `Closed` there, make the channel in a function that starts the workers and returns only the
`Sender`:

```sigil
fn start_pool(size: int32) -> Result[Sender[Job], WorkerError]:
    let (jobs, inbox) = try worker.channel[Job](16)
    for _ in 0..size:
        let _ = try worker.spawn(work, inbox)
    return Ok(jobs)
```

### When a job fails

A wrong job, such as an index out of range, ends its worker
([SEP-045](045-workers-and-isolates.md)). Its job is lost, the others go on. To keep the number of
workers, somebody starts a new one. The `join` gives an error for a worker that trapped, and for one
whose `work` returned an `Err`:

```sigil
async fn keep(inbox: Receiver[Job]) -> Result[None, WorkerError]:
    loop:
        let failure = match await worker.join(try worker.spawn(work, inbox)):
            Ok(_) => ''
            Err(error) => error.message
        if failure == '':
            return Ok(None)
        print(`a new worker starts, because one ended: {failure}`)
```

A job can also fail in the ordinary way, and its worker goes on. The answer is then a `Result`. An
`Error` cannot cross, and `worker.sendable` keeps its message, as a `join` does
([SEP-045](045-workers-and-isolates.md#errors-that-cross)). So who waits for an answer has one
`Result` with a `WorkerError`:

```sigil
record Job:
    path: string
    answer: Sender[Result[string, WorkerError]]

fn resize(path: string, width: int32) -> Result[string, Error]

async fn work(jobs: Receiver[Job], width: int32 = 640) -> Result[None, Error]:
    loop:
        let job = try await worker.recv(jobs)
        if job is Job:
            try await worker.send(job.answer, worker.sendable(resize(job.path, width)))
        else:
            return Ok(None)
```

What all jobs share, such as the `width`, is an argument of the worker:
`worker.spawn(work, inbox, width=320)`.

`main` spawns one `keep` for each worker. Who waits for the lost answer needs a time limit. The
same loop keeps the workers of a server with `shared=true` ([SEP-064](064-tcp-servers.md)) alive,
so an error in one handler does not stop the service.

### Pool or `shared=true`?

- Handlers that mostly wait for the network: one loop for each core, with `shared=true`.
- A few handlers that compute, or call C code that blocks: a pool beside them.

Sockets stay where they were accepted. Only the data of a job goes to the pool.

## Implementation notes

- The queue already had a lock and a list of the waiting receivers. It got a count of receivers in
  place of a flag. A message goes to the receiver that waits longest.
- Each message has a number, so one that comes back finds its place. Each worker knows the results
  of `recv` that it holds, and gives back the ones that nobody saw when it traps.
- Tests, in `tests/e2e/workers/test_pools.py`, with TSan and ASan: no message lost or given twice
  with 8 workers; cancel while a message arrives; close with waiting receivers; the last receiver
  that ends by a trap; messages on their way to a worker that traps.

## Alternatives considered

- **A type `Pool` with `submit(function, value)`**. It reads well, but functions cannot go to
  another worker, so each pool would have one function, which is the loop above. It can be added
  on top.
- **A new kind of channel** for several receivers. Two kinds to choose from, and the second can do
  all that the first does.
- **Closures that move to another thread.** They share memory, which SEP-045 rules out.

## Decisions

| Question | Decision |
|---|---|
| Change every channel, or add an option `shared=true`? | every channel: there is nothing to choose |
| How does the ordinary failure of a job reach who asked? (#604) | in the answer, as a `Result[T, WorkerError]`: `worker.sendable` makes it. `send` does not convert by itself: a message has the type of its channel |

## Not included

- Priorities, and jobs that a worker takes from the queue of another.
- Stopping C code that blocks. Only the end of the process does that.

## See also

- [SEP-045: Workers and Isolates](045-workers-and-isolates.md)

## Revision history

### Update — 2026-12-28

- Recorded worker isolation as a prerequisite for pools and linked TCP and HTTP
  applications.
