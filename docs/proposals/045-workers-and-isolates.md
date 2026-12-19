---
sep: 045
status: accepted
proposed: 2026-12-18
approved: 2026-12-18
implemented:
superseded-by:
---
# Workers and Isolates

> **Status:** accepted. Design only; nothing is implemented. Depends on
> SEP-023 Tasks and the SEP-040 executor; anonymous shared memory comes from
> SEP-044.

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

All access goes through `std.worker` (SEP-042), in `src/std/worker.sl`. No
keyword or global builtin is added. Shared memory is `SharedBuffer` from
`std.shared` (SEP-044).

```sigil
import std.worker as worker
from std.worker import Worker, Sender, Receiver, WorkerError
import std.shared as shared
from std.shared import SharedBuffer
```

`Worker[R]`, `Sender[T]`, and `Receiver[T]` are compiler-owned opaque handle
types, like `TcpStream`: no fields, no public constructor, no `==`, print
form, or hash; allowed in collections and captures, rejected in records.

```sigil
module std.worker

export record WorkerError:
    code: string
    message: string
```

The module's Sigil code is only the error record; every operation needs the
runtime. Calls are written qualified (`worker.spawn`, `worker.cancel`), which
avoids any question about the SEP-023 builtins `spawn` and `cancel`.
Native table entries:

| Native | Signature |
|---|---|
| `spawn[A, R]` | `(entry: Callable[A, R], argument: A) -> Result[Worker[R], WorkerError]` |
| `join[R]` | `(worker: Worker[R]) -> Task[Result[R, WorkerError]]` |
| `cancel[R]` | `(worker: Worker[R]) -> None` |
| `channel[T]` | `(capacity: int32) -> Result[tuple[Sender[T], Receiver[T]], WorkerError]` |
| `send[T]` | `(sender: Sender[T], value: T) -> Task[Result[None, WorkerError]]` |
| `recv[T]` | `(receiver: Receiver[T]) -> Task[Result[Option[T], WorkerError]]` |
| `close[T]` | `(sender: Sender[T]) -> None` |
| `cpu_count` | `() -> int32` |

This SEP amends SEP-042 in one point: native entries of `std.worker` may have
type parameters. Their lowering receives the type-ops descriptor of each type
argument, which the runtime already uses for collections, to copy, move, and
release values of that type. Calls are specialized per type, like any generic
function (SEP-021).

The compile-time rules below cannot be written in a `.sl` file. The analyzer
applies them at calls of these natives, keyed on their `std.worker` identity,
as SEP-040 does for its compiler-owned types.

### Example

```sigil
import std.worker as worker
from std.worker import Worker, Sender, WorkerError

fn sum_squares(bounds: tuple[int64, int64]) -> int64:
    let (low, high) = bounds
    let total: int64 = 0
    for i in range(low, high):
        total += i * i
    return total

async fn produce(out: Sender[int64]) -> None:
    for i in range(1000):
        let _ = await worker.send(out, int64(i))
    worker.close(out)

async fn main() -> Result[None, WorkerError]:
    let parts: list[Worker[int64]] = []
    for k in range(4):
        parts.append(try worker.spawn(sum_squares, (int64(k) * 1000000, int64(k + 1) * 1000000)))
    let total: int64 = 0
    for part in parts:
        total += try await worker.join(part)

    let (tx, rx) = try worker.channel[int64](64)
    let producer = try worker.spawn(produce, tx)
    while true:
        let next = try await worker.recv(rx)
        if next == None:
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

### Entry function

`worker.spawn(entry, argument)` starts a thread that calls `entry(argument)`
and returns the handle at once. `entry` must be written as the name of a
top-level function of a module (local or imported, including a generic
function with all type arguments fixed, and `std` natives). Rejected with
E0330:

- lambdas, local functions, methods and bound methods;
- a `Callable` value held in a variable, parameter, field, or collection;
- a decorated function, because its value is whatever the decorator
  returned, possibly a closure;
- a function with other than exactly one parameter (pass a tuple or a record
  for several values, `None` for none).

The rule means a Sigil wrapper cannot forward its own `Callable` parameter to
`worker.spawn`; that is intended, since a parameter can hold a closure.

The entry's effect set must contain no user effect (E0331). Handlers of the
spawning code do not exist in the worker. Inferred `Blocking` is allowed: it
blocks only the worker's thread, which makes workers the place for blocking
calls. Inside the worker, code may use `handle` and its own effects freely.

An entry declared `async fn f(a: A) -> T` runs as the worker's async main: the
worker's executor starts, runs it and every Task it spawns, and joins them as
SEP-023 joins `async main`. Its `Worker` is `Worker[T]`. A synchronous entry
runs directly on the thread's stack.

### Sendable types

A value crosses between runtimes in four places: the spawn argument, the
entry's result, `send`, and `recv`. Its type must be sendable; otherwise the
call is rejected with E0329 at the instantiation of `spawn`, `channel`, or the
entry, after generic specialization. Sendable:

- `None`, `bool`, `byte`, `char`, every integer and float type, `complex`,
  `string`;
- arrays, lists, sets, maps, tuples, `Option`, `Result`, and unions whose
  component types are all sendable;
- every record type: SEP-016 already excludes classes, closures, and handles
  from record fields;
- `SharedBuffer` (shared, see below), `Sender[T]` (aliased), and
  `Receiver[T]` (transferred).

Every other type is not sendable, notably classes (their identity and
mutable fields would silently split into two objects), protocol values (they
may hold a class), functions and `Callable` values, iterators, Tasks,
`Worker` handles (join only from the spawning runtime), `TcpStream`, `Child`,
and `Pipe`. A class can be sent by converting it to a record first.

### Copy and move

Crossing a boundary always behaves as a deep copy: the receiver gets an equal
value, and the sender's value is unchanged and independent. Aliasing inside
one message is preserved (a list that appears twice in the message arrives as
one list referenced twice), and frozen values stay frozen. Two messages never
share anything.

The runtime skips the copy when it can prove nobody would notice. A crossing
consumes one reference to the value: a temporary (a call result, a literal, a
constructor) gives its own reference, and a named binding gives a retained
extra one. The runtime walks the value's managed objects; if each is reached
once and has refcount 1, the graph is handed over as is (a move, Pony's `iso`
checked at run time). Otherwise it copies and drops the consumed reference.
Scalars inside a collection are not visited, so moving a `list[int64]` of any
length is O(1); moving a `list[string]` is one refcount check per string with
no allocation.

So `worker.send(out, build_rows())` moves, while sending a named list that
the sender still holds copies. A future last-use analysis can make named
bindings move too without changing any program's meaning. The entry's result
is usually a temporary, so a worker hands a large result to `join` without a
copy.

`send` takes its copy or move when its Task is scheduled, like a SEP-040
write snapshot: later changes by the sender are never seen by the receiver.

Deferred: sharing frozen values without a copy. It needs an atomic count on
those objects only (BEAM's refc binaries); the representation change belongs
in its own SEP, measured against this one.

### Shared memory

`shared.allocate(size)` (SEP-044) creates an anonymous `SharedBuffer`.
Sending it shares it: the receiver gets its own handle to the same bytes, and
the mapping lives until the last handle in any runtime is released. All
SEP-044 views and sequentially consistent atomics apply unchanged. It is the
only mutable memory two workers see. STM and locks are deferred.

### Channels

`worker.channel[T](capacity)` creates a bounded multi-producer,
single-consumer channel; `capacity` from 1 to 2^20, otherwise
`Err(invalid_argument)`.

- `send(sender, value)` enqueues a copy or move of `value`. Its Task suspends
  while the channel holds `capacity` undelivered messages, which gives
  backpressure without polling. It returns `Err(closed)` once the channel is
  closed or its receiver is gone; the value is then dropped.
- `recv(receiver)` returns the oldest message, suspending while none is
  queued. It returns `Ok(None)` once the channel is closed and drained, which
  happens after `close` or when every `Sender` handle in every runtime is
  released.
- `close(sender)` closes the sending side for every alias in every runtime.
  It is idempotent. Messages already queued are still delivered.
- Messages from one sender runtime arrive in send order. Messages from
  different runtimes interleave in an unspecified order.
- Sending a `Sender` creates an alias in the receiving runtime. Sending a
  `Receiver` transfers it: when the message is delivered, every alias in the
  old runtime becomes closed (`recv` returns `Err(closed)`), and the new
  runtime owns the receiving end. At most one runtime can receive.

### Join, cancel, and failure

`worker.join(w)` completes when the worker ends. Several awaiters share one
result, cached on the handle. Cancelling an awaiter does not affect the
worker (SEP-023).

| Worker outcome | `join` result |
|---|---|
| entry returned `value` | `Ok(value)` (a `Result` returned by the entry stays nested) |
| trapped | `Err` with code `trapped`, message the trap text |
| async entry cancelled by `worker.cancel` | `Err` with code `cancelled` |
| thread could not start | `spawn` itself returns `Err` with code `worker_failure` |

`worker.cancel(w)` asks the worker to stop. An async entry receives a SEP-023
cancellation of its main Task, delivered at its next suspension point; its
cleanup and child Tasks unwind normally. A synchronous entry has no
suspension point and runs to completion; `cancel` cannot stop a CPU loop.
`cancel` after completion is a no-op.

A trap in a worker does not end the process. The worker prints
`worker trapped: <message>` to stderr, stops, and its `join` returns
`Err(trapped)`. The objects it owned are leaked, not freed: they may be in an
inconsistent state, and leaking a bounded amount once per trap is safer than
running releases through half-updated objects. Native resources that other
runtimes share (channel endpoints, `SharedBuffer` mappings, nested worker
handles) are tracked in a per-runtime registry and released, so other
runtimes see channels close and mappings unmap normally. Its libuv handles
are closed and its child processes are killed and reaped (SEP-044).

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
  `print` calls in any runtime: the runtime holds the stream lock
  (`flockfile`) for the whole call, so a printed line never interleaves with
  another. The order of lines from different workers is unspecified.
- **stdin.** `input()` reads one whole line under the stdin lock and may be
  used in any worker. `io.read_line()` works only in the main runtime in this
  SEP; in a worker it returns `Err(invalid_argument)`, because SEP-040's stdin
  reader is a single per-process reader.
- **Processes.** A worker may use `std.process`. Each runtime spawns on its
  own loop; libuv dispatches `SIGCHLD` to the right loop.

## Errors

`WorkerError` is a plain record with the SEP-018 shape. Codes:
`invalid_argument`, `trapped`, `cancelled`, `closed`, `worker_failure`.
`async main` may return `Result[None, WorkerError]`; an `Err` prints
`worker error [code]: message` to stderr and exits with status 1, matched by
`std.worker` identity. SEP-023's list of `main` return types gains it when
this SEP is implemented.

New compile-time codes, registered in SEP-034:

| Code | Meaning |
|---|---|
| `E0329` | Type is not sendable between workers |
| `E0330` | Worker entry is not a top-level function with one parameter |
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

Audit of mutable global state in `src/runtime/` and in generated code:

| Place | State | Today | Required |
|---|---|---|---|
| `tasks/executor.c` | `executor` (ready queue, current Task, root scope, backend hooks) | process global | `_Thread_local` |
| `tasks/uv_backend.c` | `loop`, `loop_open` | process global | `_Thread_local`; one loop per runtime |
| `strings.c` | `allocations`, `cleanup_registered`, `atexit(cleanup_strings)` | process global, unsynchronized | no caller today; remove in a separate refactor commit before stage 2, or make thread-local |
| `print.c` | writes to `stdout` in several `fputs` calls; `sigil_assert_abort` redirects stdout | relies on stdio locks per call | hold `flockfile(stdout)` for each `print` call; assert path goes through `sigil_trap` |
| `input.c` | `fgetc(stdin)` loop | lock per character | hold `flockfile(stdin)` for the whole line |
| `effects.c` | `active_clone`, `clone_work`, `release_work` | `_Thread_local` | none |
| `ownership.c` | `active_snapshots` | `_Thread_local` | none |
| `ownership.c` | `next_class_id` | `_Atomic` | none (ids stay process-unique) |
| `fiber/fiber.c` | `thread_context`, `running`, `stack_cache`, `cached_stacks` | `_Thread_local` | none |
| codegen | module `let` / `const` globals (`_declare_module_globals`) and decorated function slots (`*.decorated`) | LLVM globals | `thread_local(localexec)` in programs that import `std.worker`; initialized per runtime |
| codegen | string literal bytes, vtables, type-ops tables, class tokens | constants | none: read-only, shared |
| process | `SIGPIPE` disposition, environment, working directory | process global | stays process-wide; documented |

llvmlite's `ir.GlobalVariable` has no thread-local flag, so codegen emits the
attribute with a small subclass. Programs that do not import `std.worker`
keep plain globals and unchanged IR.

### Threads

- Location: `src/runtime/workers/` (`worker.c`, `channel.c`), compiled and
  linked only into programs that import `std.worker`, with `-pthread` and
  libuv. Other programs link neither.
- Each worker is a `pthread` with an 8 MiB stack and the default guard page,
  the size of a Linux main thread; not configurable. Async Tasks inside it
  use SEP-040 fiber stacks as usual.
- A runtime has a mailbox: a mutex-protected list of wake records plus one
  `uv_async_t`. Another thread never touches a Task or a Sigil value of that
  runtime: it marks a wait record and posts it, then calls `uv_async_send`.
  The async callback, on the owner's loop thread, makes the Tasks ready.
- A channel is a native block: a bounded ring of message pointers under a
  mutex, atomic sender and handle counts, the closed flag, the owning
  receiver runtime, and the lists of waiting receive and send records. A
  lock-free MPSC queue is a later optimization if the throughput target
  needs it.
- A message is a graph of fresh or moved objects that no runtime references.
  It is built on the sending thread and adopted by the receiving one; the
  mutex hand-off orders the memory accesses. A message nobody receives is
  released by whichever thread drops the last channel reference: releasing a
  graph that nothing else references is safe on any thread.
- Type ops gain two entries, generated per type: `transfer` (deep copy with
  an address memo, preserving aliasing and frozen flags) and `unique` (the
  move check). The memo reuses the hash map of the SEP-022 frame cloner in
  `effects.c`.

### Traps

Every user-visible trap is routed through one runtime function,
`sigil_trap(message)`, which never returns. Today some traps call `abort()`
from codegen and others lower to `llvm.trap`; both become calls to
`sigil_trap`. On the main thread it prints the message and aborts as today
(the exit signal of former `llvm.trap` sites changes from `SIGILL` to
`SIGABRT`). On a worker thread it switches from the current fiber to the
thread's root context, `longjmp`s to the worker trampoline on that same
stack, and the trampoline puts the runtime in abandon mode: native callbacks
free only native memory and never call Sigil release functions, the registry
releases shared native resources, the loop closes its handles, and the
thread reports `trapped` and exits.

## Ownership and safety

- No Sigil object is reachable from two threads at once, so non-atomic
  refcounts stay correct. The only cross-thread counts are native and atomic:
  channel blocks, `SharedBuffer` blocks, worker blocks.
- A move hands over a graph only when the consumed reference is the only one
  to every object in it.
- Values that hide identity or code (classes, closures, protocol values,
  handles) are rejected at compile time, not copied silently.
- ThreadSanitizer runs the runtime C harnesses for workers and channels in CI,
  next to the existing ASan runs.

## Performance

Targets hold on the Linux CI runner and are deliberately loose. Program-level
tests live in `tests/performance/test_worker_performance.py`, marked `e2e`
and `performance` with `E2E_SKIP`. They compile with `compile_program` from
`tests/e2e/native_harness.py`, measure wall time with `time.perf_counter()`
around `subprocess.run` of the compiled program, subtract a baseline program
(empty `async main`), and use a 30 s timeout. The move/copy test is a C
harness in `tests/performance/test_worker_transfer.py`, built with
`tests/e2e/tasks/c_harness.py`, and times each operation in C with
`clock_gettime(CLOCK_MONOTONIC)`.

| Test | Workload | Assertion |
|---|---|---|
| spawn and join | 200 sequential `spawn` + `join` of an entry returning its argument | all results correct; under 1.0 s |
| round trip | 10,000 `int64` ping-pongs between main and a worker over two channels | under 1.0 s (100 us per round trip) |
| throughput | a worker sends 1,000,000 `int64` messages through a channel of capacity 1024 | sum correct; under 2.0 s |
| move versus copy (C) | transfer a `list[int64]` of 8,388,608 elements (64 MiB) with refcount 1, then with refcount 2 | move under 1 ms; copy at least 50 times slower than move |
| large result | a worker builds and returns a 64 MiB `list[int64]` | program time at most the 1-worker build time plus 0.3 s |
| atomics | 4 workers each do 1,000,000 `atomic_add_i64` on one anonymous `SharedBuffer` | final value exactly 4,000,000; under 2.0 s |
| parallel speedup | the same CPU-bound integer loop split over 1 and over 4 workers | 1-worker time divided by 4-worker time above 2.5; skipped when `len(os.sched_getaffinity(0)) < 4` |

The speedup test calibrates its loop size so the 1-worker run takes at least
1 s, and runs each variant twice, keeping the faster run.

## Implementation stages

Each stage is one pull request with its tests.

1. **Module, native table, and checks.** Ship `src/std/worker.sl`, its
   native table entries with type parameters, the opaque types, and
   E0329-E0331 in the analyzer. Tests: analyzer tests for each code and each
   sendable rule, `--check` and JSON diagnostics.
2. **Per-runtime state.** Make the executor and loop thread-local, add the
   `print` / `input` locks, emit thread-local module globals and run module
   initializers per runtime, resolve `strings.c`. Tests: a C harness that
   runs two runtimes on two threads under TSan; IR size unchanged for
   programs without `std.worker`.
3. **Transfer.** `transfer` and `unique` type ops for every sendable type.
   Tests: C harness for aliasing, frozen flags, cycles, moves; the move
   versus copy performance test.
4. **Workers.** `spawn`, `join`, synchronous entries, `sigil_trap` routing
   and abandon mode, exit joins, `cpu_count`. Tests: results, traps of each
   kind becoming `Err(trapped)`, nested workers; spawn-and-join, large-result,
   and speedup performance tests.
5. **Async entries and channels.** Mailboxes, `cancel`, `channel`, `send`,
   `recv`, `close`, `Receiver` transfer, deadlock accounting. Tests: ordering,
   backpressure, close and drain, cancellation; round-trip and throughput
   performance tests.
6. **Shared memory.** Sending `SharedBuffer` (needs SEP-044 stage 2). Tests:
   the atomics performance test, unmap after the last handle.
7. **Documentation.** `docs/lang/` page and runnable `docs/examples/`
   programs; set this SEP to `partial` (Windows deferred, as in SEP-040).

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
- **Blocking `join` for synchronous code.** Rejected: one way to wait, and a
  blocking join in async code would stall its loop.

## Open questions

None. Deferred by decision: zero-copy frozen sharing, STM, worker pools,
cross-worker deadlock detection, `io.read_line` in workers, Windows.

## See also

- [Child Processes and Shared Buffers](044-process.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Async and Await](023-async-await.md)
- [Algebraic Effects](022-effects.md)
- [Standard Library Modules](042-standard-library-modules.md)
- [Structured Type Diagnostics](034-structured-diagnostics.md)
- [SEP index](README.md#sep-index)
