# Memory Safety

**Status: implemented.** Tested on Linux with x86-64 processors; see
[Where this is tested](#where-this-is-tested).

This page says what Sigil promises about memory, what it does not promise, and in which
order Tasks and workers see the changes of each other. A compiler and its runtime are
programs too, and programs have faults: nothing here is a proof.

## What the language prevents

In code without `unsafe:`, a program does not do these things. Either the compiler
refuses the code, or the program stops with a message.

| Mistake | What happens | Design |
|---|---|---|
| Use an object after it is freed | It stays while something refers to it, also when a loop changes the collection that it reads | [SEP-006](../../proposals/006-control-flow.md) |
| Read or write outside a list, a string, a matrix, or a `SharedBuffer` | The program stops, and says the index and the length | [SEP-009](../../proposals/009-collections.md), [SEP-044](../../proposals/044-process.md) |
| Use a value that is not there | Only an `Option` can be `None`, and the compiler makes you check it | [SEP-003](../../proposals/003-primitive-types.md) |
| Read a field that has no value yet | The compiler refuses the constructor | [SEP-012](../../proposals/012-classes.md) |
| Compute an integer that does not fit its type | The program stops | [SEP-004](../../proposals/004-operators.md) |
| Call functions too deep | The program stops with `stack overflow` | [SEP-023](../../proposals/023-async-await.md) |
| Change one object from two threads | Workers share no objects, and the compiler refuses to send what cannot be copied | [SEP-045](../../proposals/045-workers-and-isolates.md) |

## What the language does not prevent

- **Mistakes in C code and in `unsafe:`.** C can write anywhere in the memory of the
  program. The block marks [the calls that you answer for](09-c-ffi.md#call-a-c-function).
- **Memory that is never freed.** Two objects that refer to each other stay until the
  program ends. The linter and `sigil test` find many of them; repair them with a
  [`Weak`](../std/language/weak.md).
- **Races in the logic.** No memory breaks, but the result can be wrong. See
  [the example below](#tasks-take-turns).
- **Waiting for ever.** The program ends with `deadlock: all tasks are waiting` only when
  the Tasks wait for each other alone. Workers that wait for each other, or a Task that
  waits for a message that nobody sends, wait without a message.
- **Unfair turns.** A loop without an `await` keeps all other Tasks of its thread waiting.
- **Faults of the compiler, the runtime, or a C library** that the runtime uses.

On Linux, [`sigil test --sanitize=address`](../02-intermediate/09-testing.md#memory-errors-of-c-code) finds many wrong
accesses in your own `unsafe:` code, and in the C code that it calls, while your tests run.

## Tasks take turns

All Tasks of a worker, or of the main program, run in one thread. The running Task goes on
until one of these places:

- an `await` that has to wait: for a Task that has not ended, or for a timer, a file, a
  socket, or a channel;
- an `await` of `send` or `recv` of a channel, or of `write` or `close` of a socket or a pipe, also
  when it does not have to wait;
- the end of a [`handle`](01-effects.md) that starts Tasks, and of a
  [group](02-async.md#groups-of-tasks);
- the end of the Task.

An `await` of a Task that has already ended goes on at once. Nothing else gives the turn
away: not a call, `spawn`, `cancel`, `print`, or the next value of a generator. So a change
without an `await` in it is whole for every other Task. With one, it is not:

```sigil
let balance = 100

async fn pay(amount: int32) -> None:
    if balance >= amount:
        await write_receipt(amount)      # another Task can pay here
        balance -= amount                # so this can go below 0
```

Check and change on the same side of the `await`. Tasks that are ready run in the order in
which they became ready. See [SEP-040](../../proposals/040-concurrent-executor-and-async-io.md#where-a-task-lets-others-run).

## Workers share only what you send

Workers run at the same time, each with its own objects and its own module variables. Two
things connect them: [channels](16-workers.md#send-values-while-a-worker-runs), and the bytes
of a [`SharedBuffer`](11-shared-memory.md).

A message is a copy from the moment of the call of `send`. The messages of one sender arrive
in order; those of different senders mix.

The objects of a worker need no order between workers, because nobody else sees them. The
bytes of a `SharedBuffer` do. What one side wrote before the left column is there for the
other side after the right column:

| One side | The other side |
|---|---|
| `worker.spawn(f, buffer)` | the start of `f` |
| `worker.send(out, message)` | the `recv` that gives this message |
| `worker.close(out)` | the `recv` that gives `None` |
| the end of a worker | the `join` that gives its result |
| `atomic_store`, `atomic_add`, or `compare_exchange` that writes a value | `atomic_load`, `atomic_add`, or `compare_exchange` that finds this value |

All atomic operations have one order, which is the same for every worker and process.
`get` and `set` give no order. When another worker writes at the same time, `get` gives an
old value or a new one, and a mix of both when the offset is not a multiple of the size.
`read_bytes` can always give a mix. See
[SEP-045](../../proposals/045-workers-and-isolates.md#what-orders-the-shared-memory) and
[SEP-044](../../proposals/044-process.md#atomics).

## When a program stops

A mistake that the compiler cannot see stops the main program or the worker where it
happens. No `finally` runs.

| | In the main program | In a worker |
|---|---|---|
| Who ends | the whole program, with its workers | only the worker; `join` gives an `Err` with the reason `Trapped` |
| Files, sockets, databases | the system closes them | the runtime closes them |
| Text that is not yet in its file | written for an index out of range, lost for the others | lost |
| Memory | the system takes it back | stays until the program ends: about 16 MB for 100,000 small objects |

No memory left, a stack overflow, and `process.exit` end the whole program, also from a
worker. An `Err` is no mistake of this kind: use a [`Result`](../03-advanced/03-result.md)
for what can go wrong in a correct program. See
[SEP-045](../../proposals/045-workers-and-isolates.md#join-cancel-and-failure).

## Where this is tested

| System | Tests |
|---|---|
| Linux, x86-64 | the whole suite each night. Programs also run under AddressSanitizer, UndefinedBehaviorSanitizer, and ThreadSanitizer, which look for faults of the memory and between threads |
| Linux, ARM 64 | the code is there, and no regular test runs it |
| macOS | best effort: no regular test, and no workers |
| Windows | files, async code, and workers do not work yet |

[Previous: Compile-time values](18-comptime.md) | [Expert](README.md) | Next: [Planned features](planned.md)

Designed in: [SEP-023: Async and Await](../../proposals/023-async-await.md), [SEP-038: Foreign Function Interface](../../proposals/038-ffi.md), [SEP-040: Concurrent Executor and Async I/O](../../proposals/040-concurrent-executor-and-async-io.md), [SEP-044: Child Processes and Shared Buffers](../../proposals/044-process.md), [SEP-045: Workers and Isolates](../../proposals/045-workers-and-isolates.md), [SEP-092: Weak References](../../proposals/092-weak-references.md).
