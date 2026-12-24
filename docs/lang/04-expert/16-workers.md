# Workers

**Status: implemented.** Linux only. See
[SEP-045](../../proposals/045-workers-and-isolates.md).

Async code waits for many things at once, but it computes on one processor. A
worker runs a function in a thread of its own, so four workers can use four
processors:

```sigil
import std.worker as worker
from std.worker import Worker, WorkerError

fn sum_squares(limits: tuple[int32, int32]) -> int64:
    let (low, high) = limits
    let total: int64 = 0
    for number in low..high:
        total += int64(number) * int64(number)
    return total

async fn main() -> Result[None, WorkerError]:
    let started: list[Worker[int64]] = []
    for part in 0..4:
        started.append(try worker.spawn(sum_squares, (part * 1000, (part + 1) * 1000)))
    let total: int64 = 0
    for one in started:
        total += try await worker.join(one)
    print(total)
    return Ok(None)
```

This prints `21325334000`. Run
[`21f-workers.sl`](../../examples/04-expert/21f-workers.sl) for a program with
results, channels, shared memory, and a failure. The signatures are in
[`std.worker`](../std/worker.md).

## Start a worker

`worker.spawn(function, argument)` starts the thread and returns at once. The
function is the name of a function at the top level of a module, with one
parameter. Use a tuple or a record for several values, and `None` for no value.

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
be the parameter or the result of the function that starts a worker: send a list, and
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
        total += next ?? 0
    return Ok(total)
```

The channel keeps at most 64 numbers here. A `send` to a full channel waits, so a
fast worker cannot fill the memory.

`recv` gives `None` when the channel is closed and empty. A channel closes with
`worker.close(out)`, or when no worker has its `Sender` any more. If the
`Receiver` is gone, `send` returns an error with the reason `Closed`.

Any number of workers can have the `Sender`. The messages of each arrive in order,
and those of different workers mix. Only one worker has the `Receiver`: sending
it to another worker takes it from the one that had it.

For large tables of numbers that several workers change, send a
[`SharedBuffer`](11-shared-memory.md) from `shared.allocate(size)`. All of them
see the same bytes.

## Async functions in a worker

The function of a worker can be `async`. The worker then runs its own Tasks, and
ends when all of them have ended. `worker.cancel(started)` stops it at the next
`await`, and `finally` blocks run. A function that is not `async` has no such
point and runs to its end.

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
| `Trapped` | the worker ended with a mistake, such as an index outside a list |
| `Cancelled` | the worker was cancelled |
| `Closed` | the other side of the channel is gone |
| `InvalidArgument` | the capacity of the channel is not from 1 to 1048576, or a module variable of a worker calls `spawn` |
| `Other { errno }` | the system has no thread, memory or file descriptors for a worker |

A stack overflow, no memory left, and `process.exit` still end the whole program. The first
prints `Runtime error: stack overflow in a Task, a generator or a worker`.

The program ends after its workers, even when `main` returns first. Two workers
that wait for each other wait for ever: the compiler and the runtime do not
detect it.

[Previous: Refinement types](15-refinement-types.md) | [Expert](README.md) | Next: [Static verification](17-static-verification.md)

Designed in: [SEP-045: Workers and Isolates](../../proposals/045-workers-and-isolates.md).
