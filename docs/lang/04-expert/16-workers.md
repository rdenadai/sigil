# Workers

**Status: implemented.** Linux only. See
[SEP-045](../../proposals/045-workers-and-isolates.md).

Async code waits for many things at once, but it computes on one processor. A
worker runs a function in a thread of its own, so four workers can use four
processors:

```sigil
import std.concurrent.worker as worker
from std.concurrent.worker import Worker, WorkerError

fn sum_squares(low: int32, high: int32) -> int64:
    let total: int64 = 0
    for number in low..high:
        total += int64(number) * int64(number)
    return total

async fn main() -> Result[None, WorkerError]:
    let started: list[Worker[int64]] = []
    for part in 0..4:
        started.append(try worker.spawn(sum_squares, part * 1000, (part + 1) * 1000))
    let total: int64 = 0
    for one in started:
        total += try await worker.join(one)
    print(total)
    return Ok(None)
```

This prints `21325334000`. Run
[`21f-workers.sl`](../../examples/04-expert/21f-workers.sl) for a program with
results, channels, shared memory, and a failure. The signatures are in
[`std.concurrent.worker`](../std/concurrent/worker.md).

## Start a worker

`worker.spawn(function, ...)` starts the thread and returns at once. The function
is the name of a function at the top level of a module. Its arguments follow, as in
a call: by position, by name, and without those that have a default.

```sigil
fn repeat(text: string, times: int32, end: string = '.') -> string

let one = try worker.spawn(repeat, 'ha', 3)
let two = try worker.spawn(repeat, 'ha', times=2, end='!')
```

A lambda, a local function, a method, or a decorated function is error `E0330`:
it can hold objects of the code that starts the worker. A function with an
[effect](01-effects.md) of your program is error `E0331`, since the handler is
in another thread. Handle the effect inside the function.

`await worker.join(started)` waits for the end and gives the result. Several
Tasks can join the same worker, and each gets the same result.

Each worker initializes the variables of your modules again. An initializer that
calls `worker.spawn` works in the main thread, and gets the error
`InvalidArgument` in a worker. Start workers in functions.

A worker costs a thread and its own memory. Start a few, about
`worker.cpu_count()`, and give each a large part of the work.

## Workers share nothing

Two workers never use the same object. What you send to a worker is a copy, and
so is its result. A later change on one side is not seen on the other:

```sigil
let names = ['ana']
let started = try worker.spawn(shout, names)
names.append('bia')  # the worker still has ['ana']
```

When nothing else refers to a value, such as the result of a call or a new list,
it moves without a copy, whatever its size.

The variables of a module are not shared either. Each worker has its own, and
sets them when it starts, so a `print` at the top level of a file runs once for
each worker.

These types can be sent:

- numbers, `bool`, `char`, `byte`, `string`, and `None`
- lists, sets, maps, arrays, tuples, `Option`, `Result`, and unions of types that can
  be sent
- records and [enums](../03-advanced/08-enums.md) whose fields can be sent
- [matrices](../02-intermediate/11-matrices.md)
- `Sender`, `Receiver`, and `SharedBuffer`

Anything else is error `E0329`, which names the part that cannot be sent. An object
of a class has an identity and fields that change, so a copy would be another
object. A [junction](../03-advanced/04-junctions.md) cannot be sent either, so it cannot
be a parameter or the result of the function that starts a worker: send a list, and
build the junction there. For an object, send a record with the fields that the worker
needs:

```text
error[E0329]: Type 'list[Account]' is not sendable between workers: it contains Account
```

## Send values while a worker runs

A channel has a `Sender` and a `Receiver`. Give one of them to a worker:

```sigil
async fn produce(out: Sender[int64]) -> Result[None, WorkerError]:
    for number in 0..1000:
        try await worker.send(out, int64(number))
    worker.close(out)
    return Ok(None)

async fn consume() -> Result[int64, WorkerError]:
    let (out, numbers) = try worker.channel[int64](64)
    let _ = try worker.spawn(produce, out)
    let total: int64 = 0
    loop:
        let next = try await worker.recv(numbers)
        if next is None:
            break
        total += next
    return Ok(total)
```

The channel keeps at most 64 numbers here. A `send` to a full channel waits, so a
fast worker cannot fill the memory.

`recv` gives `None` when the channel is closed and empty. A channel closes with
`worker.close(out)`, or when no worker has its `Sender` any more. When no worker
has the `Receiver` any more, `send` returns an error with the reason `Closed`.

Any number of workers can have the `Sender`. The messages of each arrive in order,
and those of different workers mix.

For large tables of numbers that several workers change, send a
[`SharedBuffer`](11-shared-memory.md) from `shared.allocate(size)`. All of them
see the same bytes.

## Several workers for one queue

Any number of workers can have the `Receiver` too. Each message goes to one of
them, the first that is free. So a pool of workers is a loop:

```sigil
record Job:
    number: int64
    answer: Sender[int64]

async fn work(jobs: Receiver[Job]) -> Result[None, WorkerError]:
    loop:
        let job = try await worker.recv(jobs)
        if job is Job:
            try await worker.send(job.answer, job.number * job.number)
        else:
            return Ok(None)

fn start_pool(size: int32) -> Result[Sender[Job], WorkerError]:
    let (jobs, inbox) = try worker.channel[Job](16)
    for _ in 0..size:
        let _ = try worker.spawn(work, inbox)
    return Ok(jobs)
```

The answers come back through the `Sender` in the job, in the order in which the
workers finish. `worker.close(jobs)` ends the pool after the jobs in the queue.

A job that fails ends its worker, and the job is lost. The other workers go on,
and jobs that the worker had not seen yet go to them. So limit the wait for an
answer with [`time.timeout`](../std/chrono/time.md#time-limits-timeout), and start a new
worker when `join` returns an error.
[`21i-worker-pools.sl`](../../examples/04-expert/21i-worker-pools.sl) does both.

`start_pool` returns only the `Sender`. A function that keeps `inbox` is a receiver
too: when all workers have failed, `send` would wait for it, and not return
`Closed`.

## Async functions in a worker

The function of a worker can be `async`. The worker then runs its own Tasks, and
ends when all of them have ended. `worker.cancel(started)` stops all of them at the
next `await`, and `finally` blocks run. A function that is not `async` has no such
point and runs to its end.

## When the work can fail

The function of a worker can return `Result[T, Error]`. Its error is then an error of
the `join`, so one `try` is enough:

```sigil
fn count_words(path: string) -> Result[int64, Error]:
    let text = try fs.read_text(path)
    return Ok(text.split(' ').len())

async fn count() -> Result[int64, Error]:
    return Ok(try await worker.join(try worker.spawn(count_words, 'notes.txt')))
```

An `Error` can be any object, and objects cannot be sent. So the caller gets a
`WorkerError` with the reason `Failed` and the message of the error, without its type.
When the caller has to decide by the reason, name the type of the error:
`Result[int64, IoError]` arrives whole. `join` then gives a `Result` inside a
`Result`, because the worker itself can fail too.

In an answer of a pool, `worker.sendable(result)` does the same:

```sigil
record Job:
    path: string
    answer: Sender[Result[int64, WorkerError]]

try await worker.send(job.answer, worker.sendable(count_words(job.path)))
```

## When a worker fails

A mistake that would end the program ends only the worker. It prints
`worker trapped:` and the message to stderr, and `join` returns an error:

```sigil
match await worker.join(started):
    Ok(result) => print(result)
    Err(error) => print(`{error.reason}: {error.message}`)
```

| `error.reason` | Meaning |
|---|---|
| `Trapped` | the worker ended with a mistake: an index outside a list, a failed `assert`, a false clause of a contract |
| `Cancelled` | the worker was cancelled |
| `Failed` | the function of the worker returned an `Error` |
| `Closed` | the channel is closed, or nobody has its `Receiver` any more |
| `InvalidArgument` | the capacity of the channel is not from 1 to 1048576, or a module variable of a worker calls `spawn` |
| `Other { errno }` | the system has no thread, memory or file descriptors for a worker |

What the worker had open is closed: files, sockets, databases and child processes. No
`finally` runs, text that was not yet flushed to a file is lost, and an open
transaction is undone. The memory of its objects stays until the program ends. So a
program can start a worker again after a mistake, but it grows each time by what the
worker had in memory: a worker with 100,000 small objects leaves about 16 MB. When
that happens often, repair the mistake, or return an `Error` instead.

A stack overflow, no memory left, and `process.exit` still end the whole program. The first
prints `Runtime error: stack overflow in a Task, a generator or a worker`.

The program ends after its workers, even when `main` returns first. Two workers
that wait for each other wait for ever: the compiler and the runtime do not
detect it.

[Previous: Refinement types](15-refinement-types.md) | [Expert](README.md) | Next: [Static verification](17-static-verification.md)

Designed in: [SEP-045: Workers and Isolates](../../proposals/045-workers-and-isolates.md), [SEP-070: Worker Pools](../../proposals/070-worker-pools.md).
