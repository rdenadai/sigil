# `std.concurrent.worker`: Threads and Channels

**Status: implemented.** Linux only.

`std.concurrent.worker` runs functions in other threads, and moves values between them. Learn
it in [Workers](../../04-expert/16-workers.md).

```sigil
import std.concurrent.worker as worker
from std.concurrent.worker import WorkerError

fn double(number: int32) -> int32:
    return number * 2

async fn main() -> Result[None, WorkerError]:
    let started = try worker.spawn(double, 21)
    print(try await worker.join(started))
    return Ok(None)
```

This prints `42`. Run
[`21f-workers.sl`](../../../examples/04-expert/21f-workers.sl) for a complete
program, and [`21i-worker-pools.sl`](../../../examples/04-expert/21i-worker-pools.sl)
for workers that share a queue.

## Workers

```text
fn spawn[A, R](entry: Callable[A, R], ...) -> Result[Worker[R], WorkerError]
async fn join[R](worker: Worker[R]) -> Result[R, WorkerError]
fn cancel[R](worker: Worker[R]) -> None
fn cpu_count() -> int32
```

`spawn` calls a top-level function in a new thread. The `...` are its arguments, as in
`worker.spawn(resize, 'a.png', width=320)`. `R` is the type that the function
returns, also for an `async fn`. For a function that returns `Result[R, Error]` or
`Result[R, WorkerError]` it is the `R` in it: the error is one of the `join`. In the
initializer of a module variable, `spawn` works only in the main thread.

`join` waits for the worker and for the workers that it started, and can be called
again. `cancel` stops an async function, and the Tasks that it spawned, at the next
`await`. `cpu_count` is the number of processors that this program may use.

Only the worker that called `spawn` can use the `Worker`: it cannot be sent.

## Channels

```text
fn channel[T](capacity: int32) -> Result[tuple[Sender[T], Receiver[T]], WorkerError]
async fn send[T](sender: Sender[T], value: T) -> Result[None, WorkerError]
async fn recv[T](receiver: Receiver[T]) -> Result[Option[T], WorkerError]
fn close[T](sender: Sender[T]) -> None
```

`channel` needs its type in brackets, as in `worker.channel[string](../16)`. The
capacity is from 1 to 1048576. `send` copies the value when you call it, and then
waits while the channel is full. `recv` gives the oldest value, or `None` when
the channel is closed and empty. `close` closes the channel for every worker;
values already in it can still be read.

Both ends can be sent to any number of workers. Each value goes to one receiver,
the one that waits longest. `send` returns an error with the reason `Closed` when
the channel is closed, or when no worker has the `Receiver` any more.

`spawn` and `channel` can only be called: they are not values.

A cancelled `send` that was still waiting does not happen, and a cancelled `recv`
loses no value: another `recv` gets it.

## Errors in a message

```text
fn sendable[T](result: Result[T, Error]) -> Result[T, WorkerError]
```

An `Error` can be any object, and objects cannot be sent. `sendable` keeps its message, with
the reason `Failed`, as `join` does.

## `WorkerError`

| Field | Meaning |
|---|---|
| `reason: WorkerReason` | `Trapped`, `Cancelled`, `Failed`, `Closed`, `InvalidArgument`, or `Other { errno: int32 }` |
| `message: string` | what happened, for people |

When `main` returns a `WorkerError`, the program prints
`worker error [Trapped]: message`, with the name of the reason, to stderr and exits with status 1.

[Standard library](../README.md)

Designed in: [SEP-045: Workers and Isolates](../../../proposals/045-workers-and-isolates.md), [SEP-070: Worker Pools](../../../proposals/070-worker-pools.md).
