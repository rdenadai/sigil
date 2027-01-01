---
sep: 045
status: implemented
proposed: 2026-12-18
approved: 2026-12-18
implemented: 2026-12-23
superseded-by:
categories: [concurrency, memory]
depends-on: [040]
related: [044, 070]
---
# Workers and Isolates

> **Status:** implemented on Linux. Depends on SEP-023 Tasks and the SEP-040
> executor; anonymous shared memory comes from SEP-044. Other systems are
> future work, as in SEP-040. Since #604 an entry takes any number of arguments, and
> its `Error` is an error of the `join`.

**Guide:** [Workers](../lang/04-expert/16-workers.md), [Memory safety](../lang/04-expert/19-memory-safety.md), [`std.concurrent.worker`](../lang/std/concurrent/worker.md). **Example:** [`21f-workers.sl`](../examples/04-expert/21f-workers.sl).

## Motivation

The SEP-040 executor runs every Task on one thread. I/O overlaps, but CPU work
does not: a program cannot use a second core. A blocking call (`input()`, a
C function) also stalls every Task.

Sigil's runtime is single-threaded by construction. Refcounts are plain
integers, and the runtime assumes that only the thread running the loop
touches them. Making them atomic would slow every retain and release of every
program, also the ones that never use a thread. This SEP adds parallelism
without that cost: each worker is an isolate with its own heap objects, its
own runtime state, and its own executor, and values cross between isolates
only by copy, by move, or as flat shared bytes.

## How other languages share memory

| Language | Model | Sharing between threads |
|---|---|---|
| Erlang / Elixir | One heap per process; messages copied | Large binaries are off-heap with an atomic refcount and passed by reference; ETS tables hold shared state, copied in and out |
| Haskell (GHC) | One shared heap, immutable values, tracing GC | Immutable data shared freely; `MVar`, `IORef` atomics, and STM (`TVar`) for mutable state |
| Go | Shared heap, tracing GC | Anything, by pointer; channels and `sync` locks; races are possible and found by a race detector |
| Rust | Shared heap, no GC | `Send` / `Sync` checked at compile time; `Rc` (plain count) cannot cross threads, `Arc` (atomic count) can; `Mutex`, atomics |
| JavaScript (Web Workers, Node `worker_threads`) | One isolate per worker | `postMessage` copies (structured clone); a transfer list moves `ArrayBuffer`s; `SharedArrayBuffer` plus `Atomics` is the only shared memory |
| Dart | One isolate per worker | Messages copied; `Isolate.exit` hands its result over without a copy; immutable objects shared inside an isolate group |
| Pony | Shared heap, actors | Reference capabilities checked at compile time: `iso` values move, `val` values are shared immutable |

Two families exist. Shared-heap designs (Go, Haskell, Rust, Pony) need either
a tracing GC or atomic refcounts on every shared object, plus a type system
that tells shareable values from thread-bound ones (Rust's `Rc` versus `Arc`).
Isolate designs (Erlang, JavaScript, Dart) keep each heap single-threaded and
pay a copy at the boundary, then remove the copy where they can: moves of
unique values, transfer of buffers, and raw shared memory with atomics.

Sigil is in Rust's `Rc` position: every value has a plain count, and the type
system has no `Send`. The isolate family keeps every value representation and
single-threaded speed unchanged, and its costs (a copy per message) are
visible and local. This SEP takes it: copy by default, move when the value is
provably unique, and `SharedBuffer` as the only shared mutable memory.

## Standard library module

All access goes through `std.concurrent.worker` (SEP-042), in `src/std/concurrent/worker.sl`. No
keyword or global builtin is added. Shared memory is `SharedBuffer` from
`std.system.shared` (SEP-044).

```sigil
import std.concurrent.worker as worker
from std.concurrent.worker import Worker, Sender, Receiver, WorkerError
import std.system.shared as shared
from std.system.shared import SharedBuffer
```

`Worker[R]`, `Sender[T]`, and `Receiver[T]` are compiler-owned opaque handle
types, like `TcpStream`: no fields, no public constructor, no `==`, print
form, or hash. They are allowed in collections, captures, and records, like the
other handles of the standard library.

```sigil
module std.concurrent.worker

export enum WorkerReason:
    Trapped
    Cancelled
    Failed
    Closed
    InvalidArgument
    Other { errno: int32 }

export record WorkerError:
    reason: WorkerReason
    message: string

export fn sendable[T](result: Result[T, Error]) -> Result[T, WorkerError]
```

The module's Sigil code is the error record with its reasons, and `sendable` (see
"Errors that cross"). Every other operation needs the runtime. Calls are written qualified (`worker.spawn`, `worker.cancel`), which
avoids any question about the SEP-023 builtins `spawn` and `cancel`.
Native table entries:

| Native | Signature |
|---|---|
| `spawn[A, R]` | `(entry: Callable[A, R], ...) -> Result[Worker[R], WorkerError]`; the arguments of the entry follow it (see "Entry function") |
| `join[R]` | `(worker: Worker[R]) -> Task[Result[R, WorkerError]]` |
| `cancel[R]` | `(worker: Worker[R]) -> None` |
| `channel[T]` | `(capacity: int32) -> Result[tuple[Sender[T], Receiver[T]], WorkerError]` |
| `send[T]` | `(sender: Sender[T], value: T) -> Task[Result[None, WorkerError]]` |
| `recv[T]` | `(receiver: Receiver[T]) -> Task[Result[Option[T], WorkerError]]` |
| `close[T]` | `(sender: Sender[T]) -> None` |
| `cpu_count` | `() -> int32` |

This SEP amends SEP-042 in one point: native entries of `std.concurrent.worker` may have
type parameters. Their lowering receives a constant description of each type
argument, with which the runtime copies, moves, and releases values of that
type (see "Transfer"). Calls are specialized per type, like any generic
function (SEP-021).

Two natives take a type from one argument alone, so literals adapt to it: the
entry decides the types of the arguments of `spawn`, and the
`Sender` decides the type of the value of `send`. `worker.send(out, 5)` works
for a `Sender[int64]`.

The compile-time rules below cannot be written in a `.sl` file. The analyzer
applies them at calls of these natives, keyed on their `std.concurrent.worker` identity,
as SEP-040 does for its compiler-owned types.

### Example

```sigil
import std.concurrent.worker as worker
from std.concurrent.worker import Worker, Sender, WorkerError

fn sum_squares(low: int32, high: int32) -> int64:
    let total: int64 = 0
    for i in low..high:
        total += int64(i) * int64(i)
    return total

async fn produce(out: Sender[int64]) -> Result[None, Error]:
    for i in 0..1000:
        try await worker.send(out, int64(i))
    worker.close(out)
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    let parts: list[Worker[int64]] = []
    for k in 0..4:
        parts.append(try worker.spawn(sum_squares, k * 1000, (k + 1) * 1000))
    let total: int64 = 0
    for part in parts:
        total += try await worker.join(part)

    let (tx, rx) = try worker.channel[int64](64)
    let producer = try worker.spawn(produce, tx)
    loop:
        let next = try await worker.recv(rx)
        if next is None:
            break
        total += next ?? 0
    try await worker.join(producer)
    print(total)
    return Ok(None)
```

## Semantics

### Isolation

Each worker runs on its own OS thread with its own runtime instance: its own
SEP-040 executor and libuv loop (created on first use), its own fiber stack
cache, effect and snapshot state, and its own copy of every module-level
variable. No Sigil heap object is ever reachable from two threads. Refcounts
stay non-atomic.

A worker starts by running the module initializers of the program in its own
thread, in the same order as the main thread does, before its entry. Module
`let` and `const` values are therefore per worker: a change made by one
runtime is not seen by another, and initializers with visible side effects
(such as `print`) run once per runtime. JavaScript workers and Dart isolates
behave the same way.

An initializer in a worker cannot start another worker: that worker would run
the same initializer, and start one more, without end. There, `spawn` returns
`Err` with the reason `InvalidArgument`. An initializer in the main thread can.

### Entry function

`worker.spawn(entry, ...)` starts a thread that calls the entry with the arguments
after it, and returns the handle at once. The arguments follow the rules of a call
of the entry itself: by position, by name, with a spread, and without those that
have a default ([SEP-007](007-functions.md)).

```sigil
fn resize(path: string, width: int32, quality: int32 = 80) -> Result[string, Error]

let one = try worker.spawn(resize, 'a.png', 640)
let two = try worker.spawn(resize, 'b.png', width=320, quality=95)
```

- The entry comes first and has no name, so every name belongs to a parameter of the
  entry, also a parameter called `entry`.
- The caller evaluates the defaults, as in every call, and they cross like written
  arguments. A default that reads a module variable reads the one of the caller.
- All arguments cross as one message. A list in two arguments arrives as one list.
- An entry without parameters needs nothing after its name: `worker.spawn(work)`.
- A pool needs nothing more: it starts its workers with the same `spawn`
  ([SEP-070](070-worker-pools.md)).

`entry` must be written as the name of a
top-level function of a module (local or imported, including a generic
function with all type arguments fixed, and `std` natives). Rejected with
E0330:

- lambdas, local functions, methods and bound methods;
- a `Callable` value held in a variable, parameter, field, or collection;
- a decorated function, because its value is whatever the decorator
  returned, possibly a closure.

The rule means a Sigil wrapper cannot forward its own `Callable` parameter to
`worker.spawn`; that is intended, since a parameter can hold a closure.

`spawn` and `channel` themselves can only be called. As a value, such as
`let start = worker.spawn`, they are error E0371, since no call would check the
entry and the types.

The entry's effect set must contain no user effect (E0331). Handlers of the
spawning code do not exist in the worker. Inferred `Blocking` is allowed: it
blocks only the worker's thread, which makes workers the place for blocking
calls. Inside the worker, code may use `handle` and its own effects freely.

An entry declared `async fn f(...) -> T` runs as the worker's async main: the
worker's executor starts, runs it and every Task it spawns, and joins them as
SEP-023 joins `async main`. Its `Worker` is `Worker[T]`. A synchronous entry
runs directly on the thread's stack.

### Sendable types

A value crosses between runtimes in four places: the arguments of `spawn`, the
entry's result, `send`, and `recv`. Its type must be sendable; otherwise the
call is rejected with E0329 at the instantiation of `spawn`, `channel`, or the
entry, after generic specialization. In a generic class, that is where a
program names its type arguments, also as the base of another class. Sendable:

- `None`, `bool`, `byte`, `char`, every integer and float type, `complex`,
  `string`;
- arrays, lists, sets, maps, tuples, `Option`, `Result`, and unions whose
  component types are all sendable;
- `Matrix[T]` (SEP-059), which is one block of numbers;
- records and enums (SEP-049) whose fields are all sendable;
- `SharedBuffer` (shared, see below), `Sender[T]`, and `Receiver[T]` (both
  aliased).

Every other type is not sendable, notably classes (their identity and
mutable fields would silently split into two objects), protocol values (they
may hold a class), functions and `Callable` values, iterators, Tasks,
`Worker` handles (join only from the spawning runtime), `TcpStream`, `Child`,
`Pipe`, an open file, and junctions. The persistent collections of
`std.data.collections` are classes, so they are not sendable either: send
the result of `to_list()`, `to_map()`, or `to_set()`. A class can be sent by converting it to a
record first. The error names the part that cannot be sent, such as the field of
a record. A kind of type that the compiler gets later is not sendable until
somebody describes how it crosses. The parameters and the result of an entry follow
the same rule, and an entry with a junction in one of them gives this error at the
name of the entry. A type argument that is written counts too, as in
`worker.spawn(work[any[int32]], value)`.

### Copy and move

Crossing a boundary always behaves as a deep copy: the receiver gets an equal
value, and the sender's value is unchanged and independent. Aliasing inside
one message is preserved (a list that appears twice in the message arrives as
one list referenced twice), and frozen values stay frozen. Two messages never
share anything.

A message with a `SharedBuffer`, a `Sender`, or a `Receiver` is always copied:
the count of a handle belongs to one runtime, so the other one needs a handle of
its own. Handles are small.

The runtime skips the copy when it can prove nobody would notice. A crossing
consumes one reference to the value: a temporary (a call result, a literal, a
constructor) gives its own reference, and a named binding gives a retained
extra one. The runtime walks the value's managed objects; if each is reached
once and has refcount 1, the graph is handed over as is (a move, Pony's `iso`
checked at run time). Otherwise it copies and drops the consumed reference.
Scalars inside a collection are not visited, so moving a `list[int64]` of any
length or a matrix is O(1); moving a `list[string]` is one refcount check per string with
no allocation.

So `worker.send(out, build_rows())` moves, while sending a named list that
the sender still holds copies. A future last-use analysis can make named
bindings move too without changing any program's meaning. The entry's result
is usually a temporary, so a worker hands a large result to `join` without a
copy.

`send` takes its copy or move at the call, before its Task starts: later changes
by the sender are never seen by the receiver. The send itself happens at the
`spawn` or the first `await` of its Task, inside the call, so two sends arrive in
the order in which the program writes them. A Task that never starts drops the
value.

Deferred: sharing frozen values without a copy. It needs an atomic count on
those objects only (BEAM's refc binaries); the representation change belongs
in its own SEP, measured against this one.

### Shared memory

`shared.allocate(size)` (SEP-044) creates an anonymous `SharedBuffer`.
Sending it shares it: the receiver gets its own handle to the same bytes, and
the mapping lives until the last handle in any runtime is released. All
SEP-044 views and sequentially consistent atomics apply unchanged. It is the
only mutable memory two workers see. STM and locks are deferred.

#### What orders the shared memory

What a worker wrote to a `SharedBuffer` before the first event is visible after the second one, also
when it used the plain `set_*` calls:

| First | Second | The runtime orders them with |
|---|---|---|
| `spawn` | the start of the worker | `pthread_create` |
| `send` of a message, at its first `await` or its `spawn` | the `recv` that returns this message | the lock of the channel |
| `close`, or the release of the last `Sender` | the `recv` that returns `Ok(None)` | the lock of the channel |
| the end of a worker, also by a trap | the `join` that returns its outcome | the lock of the worker |
| an atomic that writes a value | an atomic that reads this value | sequentially consistent atomics (SEP-044) |

`cancel` orders nothing that a program can use. The locks also order other pairs, such as a `recv` and the
`send` that waited for its room; a program must not count on them. Everything else is unordered:
plain accesses are relaxed atomics, so a race gives an old or a torn value and no undefined behavior.

### Channels

`worker.channel[T](capacity)` creates a bounded channel for many
senders and many receivers ([SEP-070](070-worker-pools.md)); `capacity` from 1 to 2^20, otherwise
an `Err` with the reason `InvalidArgument`.

- `send(sender, value)` enqueues a copy or move of `value`. Its Task suspends
  while the channel holds `capacity` undelivered messages, which gives
  backpressure without polling. It returns `Err(Closed)` once the channel is
  closed or its last receiver is gone; the value is then dropped.
- `recv(receiver)` returns the oldest message, suspending while none is
  queued. It returns `Ok(None)` once the channel is closed and drained, which
  happens after `close` or when every `Sender` handle in every runtime is
  released.
- `close(sender)` closes the sending side for every alias in every runtime.
  It is idempotent. Messages already queued are still delivered.
- Messages from one sender runtime arrive in send order. Messages from
  different runtimes interleave in an unspecified order.
- Sending a `Sender` or a `Receiver` creates an alias in the receiving runtime.
  Each message goes to one receiver. A `Receiver` that is sent into its own
  channel, which an enum type permits, keeps the channel alive until somebody
  receives it: if nobody does, that channel is leaked.
- A cancelled `send` that still waits does not happen. A cancelled `recv` puts
  back a message that it has not yet returned, before the younger ones.

### Join, cancel, and failure

`worker.join(w)` completes when the worker ends. Several awaiters share one
result, cached on the handle. Cancelling an awaiter does not affect the
worker (SEP-023).

| Worker outcome | `join` result |
|---|---|
| entry returned `value` | `Ok(value)` |
| entry that returns `Result[T, Error]` or `Result[T, WorkerError]` gave `Ok(value)` | `Ok(value)` |
| the same entry gave `Err(error)` | `Err` (see "Errors that cross") |
| trapped | `Err` with the reason `Trapped`, message the trap text |
| async entry cancelled by `worker.cancel` | `Err` with the reason `Cancelled` |
| thread could not start, no memory for its stack, or no event loop for the caller | `spawn` itself returns `Err` with the reason `Other { errno }` |
| no file descriptors for the event loop of the worker | `Err` with the reason `Trapped` |

#### Errors that cross

An entry can fail in the ordinary way. Its error is then an error of the `join`, next
to those of the worker itself, so there is one `Result` and one `try`:

| The entry returns | Its handle | `Err(error)` of the entry gives |
|---|---|---|
| `Result[T, Error]` | `Worker[T]` | `Err` with the reason `Failed` and the message of the error |
| `Result[T, WorkerError]` | `Worker[T]` | that `WorkerError`, with its reason |
| `Result[T, E]` for any other `E` | `Worker[Result[T, E]]` | `Ok(Err(error))` |

An `Error` can be an object of any class, and objects do not cross. This is what
arrives of it:

- **The message**, as a copy.
- **Not its type, its code, or its reason.** An `Error` has only a `message`
  ([SEP-058](058-core-protocols.md)). The rest is known to the class or the record
  behind it.
- **Not its cause.** An error that keeps its cause does so in a field of its class.
  Put what the caller needs into the message.

A caller that decides by the reason needs an entry with the type of the error, such as
`Result[string, IoError]`. The record crosses whole, and the nested `Result` keeps it
apart from the errors of the worker.

This rule belongs to the declared type of the entry. A generic entry `fn f[T](x: T) -> T`
that gives a `Result` gives it as a value.

A message of a channel has no such rule: its type is the one of the channel. For a
channel of `Result[T, WorkerError]`, `worker.sendable(result)` makes the same change
to a `Result[T, Error]`.

`worker.cancel(w)` asks the worker to stop. An async entry receives a SEP-023
cancellation of its main Task, delivered at its next suspension point, also
when no await of the worker ever has to wait; its
cleanup and child Tasks unwind normally. An entry that is cancelled before it
starts still runs to its first suspension point. A synchronous entry has no
suspension point and runs to completion; `cancel` cannot stop a CPU loop.
`cancel` after completion is a no-op.

A trap in a worker does not end the process. The worker prints
`worker trapped: <message>` to stderr, stops, and its `join` returns
`Err(Trapped)`. The objects it owned are leaked, not freed: they may be in an
inconsistent state, and leaking a bounded amount once per trap is safer than
running releases through half-updated objects. What it has open in the system is
closed, because the runtime has lists of it that no trap can leave half changed:

- its channel ends, so other runtimes see the channels close;
- its sockets, pipes and event loop, and its child processes, which are killed and
  reaped (SEP-044). Operations that wait are cancelled as SEP-040 says, so `join` can
  wait for a DNS lookup that cannot stop;
- its open files. Text that waits in a buffer is lost, as when a contract ends a
  program, and a gzip file gets no end;
- its SQLite connections. An open transaction is undone, so the file is not locked;
- its generator stacks, which can be unmapped without resuming the generators.

Leaked with the objects are its mappings of a `SharedBuffer` and a channel end
inside a message that it built and never sent, or
inside the result of a worker that it never joined. The workers that it started are
cancelled, and `join` returns after they have ended.

The list also closes the ends that a cycle of objects holds when a runtime ends
normally.

These still end the whole process, as on the main thread, because the
runtime cannot isolate them: allocation failure, a fatal signal (stack
overflow, a segmentation fault), a runtime invariant `abort()` (a compiler or
runtime bug), and `process.exit` (SEP-044).

### Program exit

Workers follow SEP-023's rule for spawned Tasks. When `main` (sync or async)
completes, the runtime waits for every worker still running, including
workers spawned by workers, before the process exits; their results are
dropped. When `async main` is cancelled, it cancels every worker first, then
waits. A synchronous worker that never ends therefore keeps the program
alive, exactly like an endless spawned Task; `process.exit` ends it anyway.

A worker's own exit follows the same rule for the workers it spawned.

### Interactions

- **Effects.** No user effect crosses the boundary (E0331). Each runtime has
  its own handler stack.
- **Async.** A worker with an async entry has a full executor. `join`,
  `send`, and `recv` are Tasks of the awaiting runtime; a wake-up from another
  thread never runs Sigil code on that thread.
- **Deadlock detection.** A Task waiting for a `join`, `send`, or `recv`
  counts as a pending native operation, so a runtime waiting on another
  thread is not reported as `deadlock: all tasks are waiting`. A cycle of
  workers waiting on each other hangs instead; this SEP does not detect it.
- **stdout and stderr.** Each `print` call is atomic with respect to other
  `print` calls in any runtime: in a program with `std.concurrent.worker` it builds the
  whole line and writes it once. A lock would be held while the `to_string` of a
  user type runs, which could wait for another worker. The order of lines from different workers is unspecified.
- **stdin.** `input()` reads one whole line under the stdin lock and may be
  used in any worker. `io.read_line()` works only in the main runtime in this
  SEP; in a worker it returns an `Err` with the reason `InvalidArgument`, because SEP-040's stdin
  reader is a single per-process reader.
- **Processes.** A worker may use `std.system.process`. Each runtime spawns on its
  own loop; libuv dispatches `SIGCHLD` to the right loop.

## Errors

`WorkerError` is a plain record with a `reason` and a `message`
([SEP-061](061-errors-of-the-standard-library.md)).
`async main` may return `Result[None, WorkerError]`; an `Err` prints
`worker error [Trapped]: message` to stderr and exits with status 1, matched by
`std.concurrent.worker` identity. SEP-023's list of `main` return types gains it when
this SEP is implemented.

New compile-time codes, registered in SEP-034:

| Code | Meaning |
|---|---|
| `E0329` | Type is not sendable between workers |
| `E0330` | Worker entry is not the name of a top-level function |
| `E0331` | Worker entry has a user effect |

```text
error[E0329]: type `Account` is not sendable between workers
  ┌─ main.sl:12:28
   │
12 │     let w = try worker.spawn(audit, account)
   │                                     ^^^^^^^ `Account` is a class
   │
   = note: values cross workers by copy; a class has identity and mutable fields
   = help: send a record with the fields the worker needs
```

## Runtime and ABI notes

### Per-runtime state

Every static and thread-local variable of `src/runtime/` and of generated code:

| Place | State | Decision |
|---|---|---|
| `tasks/executor.c` | `executor` (ready queue, current Task, root scope, backend hooks) | per runtime |
| `tasks/uv_backend.c` | `loop`, `close_open_handles` | per runtime; one loop each |
| `fiber/fiber.c` | contexts, `running`, stack cache, signal stack | per runtime |
| `fiber/generator.c` | `running_generator` | per runtime |
| `effects.c`, `ownership.c` | clone and snapshot state | per runtime |
| `ownership.c` | `next_class_id` | shared, atomic: ids stay unique in the process |
| codegen, `enums.c` | cells of enum variants without fields | constant: the count 0 is never changed |
| `text.c`, `streams/reads.c`, `print.c` | the text under construction, the read buffer, the borrowed stdout | per runtime |
| `workers/port.c`, `workers/channel.c`, `workers/worker.c` | the port, the channel ends, the runtime, the trap message | per runtime |
| `workers/worker.c` | the workers of the main runtime; `leaving`; `sigil_workers` | shared: under a lock; atomic; set once, before the first thread |
| `std/system/process.c` | the list of running children | shared, under a lock: `process.exit` ends the children of every runtime |
| `std/system/shared.c` | the mappings that the `SIGBUS` handler knows | shared, atomic |
| `cast.c` | the C locale for number parsing | shared, set once with an atomic exchange |
| `std/system/env.c` | program arguments | shared, set before `main` and only read |
| `std/files/io.c` | the stdin reader of `io.read_line` | main runtime only |
| `testing/choices.c` | choices of a property test | main thread of a test binary |
| codegen | module variables, static fields, slots of decorated functions | per runtime: `thread_local`, set by each runtime when it starts and released when it ends. In a library, each C thread that calls an export sets its own at its first call; they are not released when that thread ends |
| codegen | text of literals, vtables, type descriptions, class tokens | constant, or never written |
| codegen, `strings.c` | the object of a literal | constant: its count 0 is never changed, and a message has the same object |
| process | signal dispositions, environment, working directory | shared by nature |

llvmlite cannot mark a variable as thread-local, so the compiler adds the
attribute to the finished text of a program that uses `std.concurrent.worker`: with the
`localexec` model in a program, and the general one in a library. Programs
without `std.concurrent.worker` keep the same IR and the same link line.

`strings.c` had a list of allocations that nothing used. It was removed.

### Threads

- Location: `src/runtime/workers/` (`worker.c`, `channel.c`), compiled and
  linked only into programs that import `std.concurrent.worker`, with `-pthread` and
  libuv. Other programs link neither.
- Each worker is a detached `pthread` with a 1 MiB stack. Its body runs on a
  fiber with an 8 MiB stack and a guard page, the size of a Linux main thread;
  not configurable. Async Tasks inside it use SEP-040 fiber stacks as usual.
- A runtime has a port: a list of wake records under a mutex plus one
  `uv_async_t`. Another thread never touches a Task or a Sigil value of that
  runtime: it marks a wait record and posts it, then calls `uv_async_send`.
  The async callback, on the owner's loop thread, completes the Tasks. A port
  refuses records once its runtime has ended.
- A channel is a native block: a list of messages with its count and capacity,
  the number of senders, the closed flag, and the lists of waiting sends and
  receives, all under one mutex. A send gives its message straight to a receive
  that waits. A lock-free queue is a later optimization if the throughput needs
  it.
- A message is a graph of fresh or moved objects that no runtime references.
  It is built on the sending thread and adopted by the receiving one; the
  mutex hand-off orders the memory accesses. A message nobody receives is
  released by whichever thread drops it: releasing a graph that nothing else
  references is safe on any thread.
- The result of a worker belongs to the runtime that started it once the worker
  has ended. Every `join` gives a reference to the same value.

### Transfer

For each type that crosses, the compiler emits a constant that describes its
shape: the kind of the value, the shapes of its parts, and their offsets. One
C function reads the shapes and checks whether the value can move; another makes
the deep copy, with a table of the objects seen so far. A part without references
has no shape, so its bytes are not visited. An enum can contain itself, so the
fields of its cells wait in a list and a chain of any length crosses without
recursion. The cell of a variant without fields is a constant, and crosses as it
is.

The alternative was two generated functions for each type, `transfer` and
`unique`. The constants are smaller, cost no compile time per function, and can be
tested from C.

### Traps

A trap of the runtime goes through `sigil_report(message)` and
`sigil_stop(status)`. In a program with `std.concurrent.worker`, a trap instruction of
generated code becomes a call to `sigil_worker_trap`. Both ask whether the
thread is a worker. The main thread ends the process as before, with the same
message and the same signal or status. An earlier version of this design changed
the signal of arithmetic traps from `SIGILL` to `SIGABRT`; nothing needs that.

A worker switches from the current fiber to the stack of the thread, and never
goes back: no `longjmp` runs through frames that hold half-changed objects. The
thread prints the message, closes what the worker has open, and gives the
outcome to those who wait. No code of the program runs there: no `finally`, no
release of an object, and no Task.

The event loop closes in this order. The operations that wait forget their Tasks, as
for a cancellation. The port refuses wakes from other threads. Then libuv runs until
its handles are closed and its threads are done with the requests of this loop. A
trap inside a callback of libuv cannot do that, since `uv_run` does not start again
in the middle of itself: the loop then stays, with five descriptors. No code of a
program runs in a callback, so today nothing traps there.

An arithmetic trap is reported as `invalid operation`.
On the main thread it prints its reason and its position before the signal, such as
`Runtime error: division by zero`.

The memory of the objects stays. This was measured for a service that starts a worker
again after each broken contract (Linux x86-64, `--optimize`; resident memory of the
process, 3 MB at the start):

| The worker has | Traps | Memory | Descriptors | Mappings |
|---|---|---|---|---|
| nothing | 1,000 | 4 MB | 10 | 51 |
| an open file | 1,000 | 4 MB | 10 | 51 |
| an event loop | 1,000 | 4 MB | 10 | 51 |
| an event loop, before it was closed | 1,000 | 67 MB | 5,010 | 4,052 |
| 1,000 objects with a string each | 1,000 | 168 MB | 10 | 52 |
| 100,000 objects with a string each | 100 | 1,644 MB | 10 | 68 |

So a trap costs what the worker had in memory, here about 165 bytes for each object,
and nothing else that grows. Giving that back in one piece needs an allocator for
each worker: the C library cannot free the memory of one thread, and libuv, OpenSSL
and SQLite use the same `malloc`. It would also have to find what another runtime
got from this one, such as a moved message or the result of a worker. Every
allocation of every program with workers would pay for it. A trap is a mistake to
repair, and a worker with much data can send it to others in parts, so the memory
stays.

A false clause of a contract or of a refinement type, and an assertion, end a worker
in the same way. A trap inside a clause prints `inside contract:` with the clause
after the message, as on the main thread.

## Ownership and safety

- No Sigil object is reachable from two threads at once, so non-atomic
  refcounts stay correct. The only cross-thread counts are native and atomic:
  channel blocks, `SharedBuffer` blocks, worker blocks.
- A move hands over a graph only when the consumed reference is the only one
  to every object in it.
- Values that hide identity or code (classes, closures, protocol values,
  handles) are rejected at compile time, not copied silently.
- ThreadSanitizer runs the runtime C harnesses and the programs of the worker tests in the nightly CI
  run, next to the ASan runs. A machine where it cannot start skips them.
- [Memory guarantees](../development/memory-guarantees.md) lists the test of each rule.

## Performance

Targets hold on the Linux CI runner and are deliberately loose. Program-level
tests live in `tests/performance/test_worker_performance.py`, marked `e2e`
and `performance` with `E2E_SKIP`. They compile with `compile_program` from
`tests/e2e/native_harness.py`, measure wall time with `time.perf_counter()`
around `subprocess.run` of the compiled program, and use a 30 s timeout. The move/copy test is a C
harness in `tests/performance/test_worker_transfer.py`, built with
`tests/e2e/tasks/c_harness.py`, and times each operation in C with
`clock_gettime(CLOCK_MONOTONIC)`.

| Test | Workload | Assertion |
|---|---|---|
| spawn and join | 200 sequential `spawn` + `join` of an entry returning its argument | all results correct; under 1.0 s |
| round trip | 10,000 `int64` ping-pongs between main and a worker over two channels | under 1.0 s (100 us per round trip) |
| throughput | a worker sends 1,000,000 `int64` messages through a channel of capacity 1024 | sum correct; under 4.0 s |
| move versus copy (C) | transfer a `list[int64]` of 8,388,608 elements (64 MiB) with refcount 1, then with refcount 2 | move under 1 ms; copy at least 50 times slower than move |
| large result | a worker builds and returns a 64 MiB `list[int64]` | program time at most 1.5 times that of a program that builds the list without a worker, plus 0.3 s |
| atomics | 4 workers each do 1,000,000 `atomic_add_i64` on one anonymous `SharedBuffer` | final value exactly 4,000,000; under 2.0 s |
| parallel speedup | the same CPU-bound integer loop split over 1 and over 4 workers | 1-worker time divided by 4-worker time above 2.5; skipped when `len(os.sched_getaffinity(0)) < 4` |

The speedup test calibrates its loop size so the 1-worker run takes at least
1 s, and runs each variant twice, keeping the faster run.

## Tests

- `tests/cli/test_std_worker.py`: the module, E0329 to E0331, and every sendable
  type.
- `tests/e2e/workers/test_runtimes.py` and `test_transfer.py`: two runtimes on two
  threads, and the transfer of values, from C.
- `tests/e2e/workers/test_values.py`, `test_endings.py`, and `test_channels.py`:
  programs. Most run three times: as built, under AddressSanitizer with leaks,
  and under ThreadSanitizer.

## Alternatives considered

- **Atomic refcounts and a shared heap (Go, Swift).** Rejected: every retain
  and release pays a locked instruction and cache-line traffic, also in
  programs that never start a thread.
- **`Send` / `Sync` in the type system (Rust).** Rejected: Sigil has one
  refcount kind; distinguishing `Rc` from `Arc` values is a type-system
  project of its own.
- **Copy classes when sent.** Rejected: two objects where the program sees
  one identity is a silent bug. A record conversion makes the copy explicit.
- **Closures as entries with copied captures.** Rejected for now: captures may
  hold classes or handles, and a top-level function makes the boundary
  obvious.
- **Shared frozen values with atomic counts (BEAM refc binaries).** Deferred;
  see "Copy and move".
- **STM or locks over Sigil values.** Deferred: they need a shared heap.
- **A worker pool behind `spawn`.** Deferred: thread start is a small part of
  the measured spawn cost; a pool can come later without changing the API.
- **`join` gives a `Result[T, Error]`.** Rejected: the error of the entry would keep
  its message and lose its type anyway, and the reasons `Trapped` and `Cancelled`
  would need a type test.
- **The name of the type of the error as a field of `Failed`.** Rejected: a program
  would compare it with a string. An entry with the type of its error gives an enum
  to compare with.
- **An entry with any error type gives one `Result`.** Rejected: only a message
  would be left of an `IoError`, which can cross whole.
- **One argument, as a tuple or a record.** This was the first form. Each function
  with two parameters needed a record and a second function around it.
- **Blocking `join` for synchronous code.** Rejected: one way to wait, and a
  blocking join in async code would stall its loop.

## Deferred by decision

No open questions remain. Deferred: zero-copy frozen sharing, STM, worker pools,
cross-worker deadlock detection, `io.read_line` in workers, Windows.

## See also

- [Child Processes and Shared Buffers](044-process.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Async and Await](023-async-await.md)
- [Algebraic Effects](022-effects.md)
- [Standard Library Modules](042-standard-library-modules.md)
- [Structured Type Diagnostics](034-structured-diagnostics.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked worker isolation to the executor, child processes and worker pools.

### Update — 2026-12-30

- Track generator stack mappings per worker so they can be released after a trap.
- Renamed the section of deferred work.
