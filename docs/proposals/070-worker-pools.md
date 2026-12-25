---
sep: 070
status: accepted
proposed: 2026-12-25
approved: 2026-12-25
implemented:
superseded-by:
---

# Worker Pools

> **Status:** accepted. Answers #505 with one change to [SEP-045](045-workers-and-isolates.md).

## Motivation

A request that resizes an image stops all other requests of its thread. The work belongs in a
worker, and starting a thread for each request does not end well. A program needs a few workers
that share a queue.

Today it cannot have that. A channel has one receiver: when a second worker gets it, the first one
loses it, and the second ends with `Closed`. The program must give each worker its own channel,
and guess who will be free first.

## Proposal

**Several workers may receive from one channel.** Each message goes to exactly one of them, the
first that is free. That is the whole change; a pool is then a loop:

```sigil
import std.worker as worker
from std.worker import Receiver, Sender, WorkerError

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
- `send` gives `Closed` when the last receiver in all workers is gone.
- A cancelled `recv` puts its message back at the front, and another receiver may take it.

Programs of today keep their meaning, except one that relied on the error of the old receiver.

### When a job fails

A wrong job, such as an index out of range, ends its worker
([SEP-045](045-workers-and-isolates.md)). Its job is lost, the others go on. To keep the number of
workers, somebody starts a new one:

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

`main` spawns one `keep` for each worker. Who waits for the lost answer needs a time limit. The
same loop keeps the workers of a server with `shared=true` ([SEP-064](064-tcp-servers.md)) alive,
so an error in one handler does not stop the service.

### Pool or `shared=true`?

- Handlers that mostly wait for the network: one loop for each core, with `shared=true`.
- A few handlers that compute, or call C code that blocks: a pool beside them.

Sockets stay where they were accepted. Only the data of a job goes to the pool.

## Implementation notes

- The queue already has a lock. It gets a list of the waiting receivers, from several event loops,
  in place of one, and a count of receivers.
- Tests: no message lost or given twice with 8 workers and 1,000,000 messages; cancel while a
  message arrives; close with waiting receivers; the last receiver that ends by a trap; TSan and
  ASan. The speed with one receiver must stay as it is.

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

## Not included

- Priorities, and jobs that a worker takes from the queue of another.
- Stopping C code that blocks. Only the end of the process does that.

## See also

- [SEP-045: Workers and Isolates](045-workers-and-isolates.md)
