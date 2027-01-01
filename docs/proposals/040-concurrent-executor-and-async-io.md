---
sep: 040
status: implemented
proposed: 2026-10-08
approved: 2026-12-18
implemented: 2026-12-22
superseded-by:
categories: [concurrency, system]
depends-on: [023]
related: [044, 056, 064, 093]
---
# Concurrent Executor and Async I/O

> **Status:** implemented on Linux. Sigil programs run on the Task executor
> through SEP-023 code generation. `std.files.io` provides `read_line`, the
> file functions, and the UTF-8 helpers, and `std.network.net` provides the TCP client
> and `resolve`. There is no macOS CI runner, and Windows is future work.

**Guide:** [Async and Await](../lang/04-expert/02-async.md), [`std.files.io`](../lang/std/files/io.md), [`std.network.net`](../lang/std/network/net.md). **Example:** [`21-async-await.sl`](../examples/04-expert/21-async-await.sl), [`21c-async-files.sl`](../examples/04-expert/21c-async-files.sl).

## Motivation

SEP-022 specifies suspension; SEP-023 defines cold `Task[T]` values and their
`await`/`spawn` surface. Neither defines how I/O becomes ready, where tasks
are scheduled, or how a program runs concurrently while one task waits for
I/O. This SEP owns that runtime boundary and its public asynchronous I/O APIs.

## Public surface and names

`std.files.io` and `std.network.net` are compiler-owned modules imported explicitly, found by
the rules of [SEP-042](042-standard-library-modules.md). Only
the `std` root path is reserved; local `io.sl` and `net.sl` continue to resolve
normally under SEP-013. The compiler does not implicitly import either module
or search a package registry. `IoError`, `NetError`, and `TcpStream` are types
exported by those modules, not lexer keywords or global builtins. Source code
imports the types by name for annotations: `from std.network.net import TcpStream`.

The global builtins `spawn` and `cancel` and the type `Task[T]` belong to
SEP-023. The existing keywords `async` and `await` also belong there. No
public `Scheduler`, `Executor`, `Reactor`, `Future`, `Promise`, or `Fiber` type
is introduced. `IO` in SEP-022 remains an ordinary user-declared effect and
does not name this runtime's private I/O operations. The `std.files.io` and `std.network.net`
natives carry no effect set: `await io.read_line()` needs no handler, and no
user-declared `effect IO` handler is involved.

The following signatures are conceptual contracts; module member access uses
Sigil's normal `import std.files.io as io` / `import std.network.net as net` syntax. Each
function returns a cold Task whose operation starts when it is awaited or
spawned. The two synchronous helpers for UTF-8 that `std.files.io` first had are now
`encoding.utf8` and `encoding.from_utf8_lossy`
([SEP-062](062-binary-and-text-encodings.md)).

| Module call | Result of calling |
|---|---|
| `io.read_line()` | `Task[Result[Option[string], IoError]]` |
| `io.read_bytes(path: string)` | `Task[Result[list[byte], IoError]]` |
| `io.read_text(path: string)` | `Task[Result[string, IoError]]` |
| `io.write_bytes(path: string, data: list[byte], atomic: bool = false)` | `Task[Result[None, IoError]]` |
| `io.write_text(path: string, text: string, atomic: bool = false)` | `Task[Result[None, IoError]]` |
| `net.resolve(host: string)` | `Task[Result[list[string], NetError]]` |
| `net.connect(host: string, port: int32)` | `Task[Result[TcpStream, NetError]]` |
| `net.read(stream: TcpStream, count: int32)` | `Task[Result[Option[list[byte]], NetError]]` |
| `net.read_exact(stream: TcpStream, count: int64)` | `Task[Result[list[byte], NetError]]` ([SEP-085](085-binary-data.md)) |
| `net.write(stream: TcpStream, data: list[byte])` | `Task[Result[None, NetError]]` |
| `net.close(stream: TcpStream)` | `Task[Result[None, NetError]]` |

The first TCP API is a **client** API: `connect`, `read`, `write`, and `close`.
Listening and accepting server connections are in [SEP-064](064-tcp-servers.md).

`net.connect` tries the addresses of a name as RFC 8305 (Happy Eyeballs) does:
IPv6 and IPv4 take turns, in the order of the resolver. The next attempt starts
250 ms after the one before, or at once when an attempt fails, and the earlier
ones go on. The first connection wins, and the others are closed. When none
succeeds, it reports the first refusal that arrived; an unreachable address
counts only when every address was unreachable. Waiting for one address at a
time would take minutes on a network that loses the packets of IPv6. A host name that is empty, contains a NUL
character, or is rejected by libuv before any lookup (too long, not encodable)
gives `InvalidArgument`.

Reads on one `TcpStream` are serialized FIFO and consume disjoint bytes;
writes on that stream have a separate FIFO queue and preserve submission
order. Read and write directions may progress concurrently. An observed
remote EOF is sticky: subsequent reads return `Ok(None)` until local close.
`net.read(stream, 0)` returns `Ok([])` without consuming data while the
stream is open, except that an already-observed EOF returns `Ok(None)`.
After local close, every new read or write returns `Err` with the reason `Closed`.
For positive `count`, `net.read` returns `Ok(bytes)` with 1 through
`count` bytes as soon as data is available; it need not fill the request.
`Ok(None)` means EOF with no remaining bytes. Buffered bytes are returned
before EOF is reported. A read failure is sticky too: every pending and later
read returns it, since a socket reports a clean EOF after a reset. The runtime
reads from the socket only while a reader waits and never more than the first
reader asked for, so unread bytes stay in the system's buffer and slow down the
peer.

`net.write` succeeds when libuv/OS completes the local write of all bytes from
that call, or returns its own error; an OS failure may follow a partial write
and cannot roll back bytes already accepted locally. Success does not guarantee
the peer received or processed the bytes. Scheduling attempts admission;
only an admitted write copies its `list[byte]` input into a native buffer.
The caller's list is never touched, and later caller mutations cannot race
the reactor.
`net.write` and `net.close` take effect inside the `spawn` or the first
`await` that starts them, before the caller's next statement: the snapshot and
the close happen there, not when the ready queue reaches the Task.
Each stream has an implementation-defined finite limit on native write chunks
waiting or in flight (now 16 chunks of 64 KiB). A write is admitted while fewer
chunks than the limit are taken. One that is larger than the whole limit is
oversized: it streams through a single place. A write whose first chunk cannot
be admitted because other writes occupy that limit returns `Err` with the reason `Backpressure`:
it accepts no bytes and takes no snapshot. The same result applies to a
second oversized write while an earlier oversized snapshot remains active.
The caller may await earlier writes and try again. A single write larger than
the native limit is allowed when its first chunk fits: one Task owns an
immutable snapshot of the whole input and streams ordered chunks through the
bounded native queue. Only one such
oversized input snapshot is admitted per stream at a time. The native limit
does not bound the memory needed for that one source snapshot; allocation
failure retains SEP-018's process-level behavior. Further queued writes keep
their FIFO position, and a full queue can still reject them with
`Backpressure`. Cancelling a queued write frees its native capacity;
cancelling an in-flight or chunked write stops later chunks but cannot undo
bytes already accepted locally. A cancelled write Task has no `Result`.

Scheduling `net.close` marks the stream closing: new operations fail with
`Closed`; outstanding accepted writes drain locally in FIFO order and retain
their individual success/error results; pending reads finish with `Closed`.
Then the stream releases its native handle. `net.close` is idempotent.
Cancelling a pending close forces native shutdown, cancels remaining writes, and releases the
handle when its final callback completes. A write failure does not prevent
the close from releasing the handle. After the drain attempt, `net.close`
returns the first failure or cancellation among outstanding writes in FIFO
order, if any; otherwise it
returns a native close failure, if any, or `Ok(None)`. Each write still retains
its own result unless cancelled. If an accepted write is cancelled while close
is pending, close still releases the handle but reports incomplete drain as
`Err` with the reason `Other` and a cancellation message at that write's FIFO
position; the write Task remains cancelled. A successful close confirms only
local queue drain, not delivery to the peer. Repeated closes observe the same
terminal result. Closing a socket that still has unread input resets the
connection, which can drop bytes that the system accepted but had not sent; a
program that needs them delivered reads until EOF first.

If a pending close is cancelled, no terminal Result exists to repeat. Once
its forced native shutdown completes, a later `net.close(stream)` returns
`Err` with the reason `Closed` rather than promising a drain.
Other close Tasks already pending on that stream also return `Err` with code
`Closed` after the forced shutdown; cancelling one close never reports a
successful drain through another.

A Task of `net.read`, `net.write`, or `net.close` is an alias of its stream
until it ends, cold or started, like any other value that names it. So
`await net.close(try await net.accept(server))` works, and a spawned read or
write goes on when the program names the stream no more; to stop it, cancel it.
When the last alias of a `TcpStream` goes away, an implicit native shutdown
starts. The native handle keeps the memory of the stream through its final
callbacks, and the event loop stays alive until the shutdown completes. A chunk
of a cancelled write can still be on its way then, and is cancelled too. Bytes
already accepted locally cannot be undone. Implicit close has no caller to
observe errors. Use `await net.close(stream)` to inspect whether accepted
writes drained locally. Streams
that globals or reference cycles still hold when the program ends are closed
then, without a drain.

`io.read_line()` serializes concurrent readers of stdin FIFO: each successful
line goes to one reader, `Ok('')` is an empty line, and EOF remains `None`
for every later reader. Cancelling a reader before line delivery removes it
from the queue. Bytes already read for that reader remain buffered: the next
complete line goes to the first active reader, or waits for a future reader
if none is active. If EOF arrives with buffered bytes but no line ending,
those bytes form a final line for the first active or future reader;
only the following read returns `None`. This also applies after cancellation
of an earlier reader, matching synchronous `input()`. Cancelled code is never
resumed. `io.write_bytes` and `io.write_text` overwrite the target; errors and
cancellation may leave a partial file. With `atomic`, they write a new file
beside the target, which then takes its name: the target has its old content or
all the new one, as with `std.files.fs`. `io.read_text` gives `InvalidData` for bytes
that are not UTF-8.
When scheduled, `io.write_bytes` copies its `list[byte]` input into a native
buffer, so later caller mutations cannot change written bytes. Its worker retains that
snapshot until its completion callback, even if the Task is cancelled.
Concurrent writes to the same path have OS-defined ordering. Paths use the
process working directory and OS permissions, not module import paths.
`io.read_bytes` accepts existing regular files; `io.write_bytes` may create a
regular file or overwrite an existing one. Directories, FIFOs, devices,
sockets, and symlinks resolving to non-regular files return `Err` with code
`InvalidArgument` (`IsDirectory` for a directory, per
[SEP-056](056-files-and-io-buffers.md)). The runtime must avoid a blocking open on such paths and
validate the opened handle's type after opening, including when a path changes
between checks. A non-regular path must not strand a file worker or delay
executor shutdown indefinitely. A pre-open path check followed by `uv_fs_open`
and a post-open type check alone cannot enforce this: the target can change
while the worker opens it. Libuv's `UV_FS_O_NONBLOCK` is unavailable on Windows,
and `uv_cancel` cannot interrupt an executing file request. Before file APIs
are delivered, each supported platform needs a demonstrated safe-open path
that preserves this guarantee under concurrent path replacement.
stdin is read by blocking `read` calls on fd 0 in a dedicated reader thread
(or `uv_queue_work`) that hands raw bytes to the loop thread. The runtime never
sets `O_NONBLOCK` on fd 0, and process exit does not wait for a reader that is
still blocked. The thread reads only while a Task waits for a line that is not
buffered yet, up to 64 KiB at a time, so a program that stops calling
`io.read_line` leaves the rest of stdin alone. A failed read gives
`Other` to the first waiting reader; the next reader tries again.
`input()` has its own C library buffer: bytes that it read ahead are lost to a
later `io.read_line`, so a program should use only one of them. The compiler
does not enforce this: it rejects `input()` inside an `async fn`, but a global
initialized with `input()` runs before `async main`. The readers keep their
different results at the end of input: `input()` gives `''`, while
`io.stdin().read_line()` and `io.read_line()` give `Ok(None)` and keep an empty
line as `Ok('')`. The guide compares them in
[Reading standard input](../lang/02-intermediate/08-files.md#reading-standard-input).
A program started with a closed stdin, stdout, or stderr gets `/dev/null` in
its place when the event loop starts, so `io.read_line` then returns `None`.
`io.read_line` returns a UTF-8 `string` using Sigil's string-decoding rules;
it replaces malformed subsequences with `U+FFFD` and removes the line ending,
as `input()` does today. File and TCP operations preserve arbitrary bytes as
`list[byte]`. The native runtime may store that list compactly without adding
a new public byte type.

Invalid counts, ports, and paths
produce `Err` with the reason `InvalidArgument` at run time. This holds for
constant arguments too: the compiler never rejects them. Waiting is `time.sleep(duration)` of
[SEP-060](060-time-and-random.md); the `io.sleep(milliseconds)` that `std.files.io` first had is gone. `net.read` counts must be nonnegative; `net.connect` ports
must be between 1 and 65535. Empty file paths or DNS hostnames are invalid.
DNS results are textual addresses; their OS-provided order is not a stability
guarantee. A lookup with no usable addresses returns `Err` with the reason
`DnsFailed`. `net.connect` may resolve hostnames internally.

## Typed errors and cancellation

Both error types are nominal records. [SEP-061](061-errors-of-the-standard-library.md) describes the
errors of `std`:

```sigil
record IoError:
    reason: IoReason
    message: string

record NetError:
    reason: NetReason
    message: string
```

The runtime maps OS errors to the platform-independent reasons of these enums
and includes operation context in `message`. Writing to a connection
that the peer has closed counts as `ConnectionReset`, and an unreachable host
as `NetworkUnreachable`. Every other failure is `Other { errno }`, with the number
of the system.
Allocation failure remains a process-level runtime failure as in SEP-018.
At an async `main` boundary, `Err(IoError)` prints
`io error [NotFound]: message` and `Err(NetError)` prints
`net error [TimedOut]: message` to stderr, then the process exits with status 1,
as SEP-018 already does for `PipelineError`. A cancelled async `main` prints
`cancelled` to stderr and exits with status 1.

`TcpStream` is a compiler-owned opaque handle type. Programs cannot construct
it, and it has no fields, `==`, print form, or hash. It may be stored in
collections and captured by closures. Cloning a multi-shot frame that holds a
`TcpStream` counts as an alias. The type name
can be imported, renamed, re-exported, and used in annotations and in `is`
tests and patterns on a union or `Option`; it is not a value.

Cancellation is not an `Err`. `cancel(task)` follows SEP-023: it abandons that
Task, cancels its awaiters, and releases owned resources when safe. Cancelling
one of several awaiters does not cancel their shared target. A native
operation that was awaited but never spawned stops when its last awaiter is
cancelled and no handle to it is left: cancelling a Task that waits in
`await time.sleep(time.minutes(1))` stops the timer, and cancelling one that waits in
`await io.read_line()` removes its reader, so it cannot take a later line.
SEP-023 applies the same rule to async functions, so a native wait reached
through `await work()` stops too. Some queued file
or DNS operations cannot be interrupted at the OS level; their workers finish,
but callbacks discard results, keep required buffers alive until completion,
and never wake cancelled user code. Cancelling a pending TCP Task removes its
read or write from the queue when possible. Local close wakes pending reads
with `Closed` unless their Tasks were cancelled; admitted writes drain unless
the close itself is cancelled.

## Executor and reactor

One event-loop thread executes all Sigil Task code. There is one scheduler: a
C FIFO ready queue, with libuv used only as the wait backend. Tasks progress
until a suspension point (see [Where a Task lets others run](#where-a-task-lets-others-run)) or completion; the
ready queue runs FIFO without preempting CPU-bound code. Each Task runs on its
own C stack (SEP-023: stackful Tasks), so existing CPS effects run unchanged
inside a Task. Cancellation is delivered only at suspension points; a Task
that completes first keeps its result, and cancelling a completed Task is a
no-op. When no Task is ready and no native operation is pending, the runtime
aborts with `deadlock: all tasks are waiting` and a nonzero exit. The reactor sleeps when no
Task is ready, wakes on I/O/timers, and queues continuations instead of
running user code reentrantly in a libuv callback. A Task is cold until
`await` or `spawn`, runs once, and caches its result for all awaiters. A
suspended Task retains its frame, handler context, and managed values.
`spawn` requires an active async executor and cannot silently enqueue work
from a synchronous `main`. A `handle` inside a Task joins children spawned
under its effect scope before it returns, suspending only the current Task.
Only async `main`, `handle` scopes, and `tasks.group`
([SEP-093](093-groups-of-tasks.md)) join children: cancelling a Task does
not cancel children it spawned outside of a `handle` and a group.
The executor may release an unobserved `Err` result from a spawned child, but
does not implicitly turn it into a failure of `async main` (SEP-023).

The C runtime uses libuv for sockets, timers, DNS, stdin, and file operations
across Linux, macOS, and Windows. Libuv may use helper workers where the OS
does not provide portable nonblocking file or DNS calls, but these workers
never execute Sigil Task code. The runtime is not thread-safe (plain
refcounts), so workers never retain or release Sigil values: snapshots are
raw C buffers, released in after-work callbacks on the loop thread. CPU work remains sequential on the event-loop
thread. Multiple tasks waiting for I/O progress concurrently, not in parallel.
Multi-shot effect continuations in SEP-022 keep their own cloning rules;
each `resume` creates an async branch with a cloned delimited continuation,
while ordinary Task `await` wake-ups resume their branch one-shot. The public
Task handle still runs and completes only once.

`async fn main` starts and owns the loop (SEP-023). Normal main completion
waits for spawned children before loop shutdown; explicit cancellation unwinds
and releases a child. Cancellation of main cancels and joins its remaining
children, waits for native callbacks, and exits nonzero rather than producing
an `Err`. A synchronous `input()` inside an async function is a
compile-time error because it blocks the entire loop; `io.read_line()` is the
replacement. Synchronous `print()` remains available but may block stdout and
is not an async I/O guarantee. Foreign blocking calls are outside this SEP.

### Where a Task lets others run

A Task switches only inside these calls of the runtime:

| Place | Call | It switches |
|---|---|---|
| `await` of a Task that has not ended, also a cold one | `sigil_task_await` | always |
| `await` of a Task that has ended | `sigil_task_await` | no; but a cancelled Task stops here |
| `await` of a `send` or `recv` of a channel, a `write` or `close` of a stream, or a write of a file | `sigil_task_await` | always, so that a loop of operations that end at once lets others run |
| the end of a `handle` that spawns, or of `tasks.group` | `sigil_task_scope_close` | while a Task of the scope has not ended |
| the work of `tasks.group` and `time.timeout` | `sigil_task_settle` | when it has not ended |
| a call of `std.network.http_sync` in a handler of its `serve` | `sigil_task_settle` | when it has not ended; no other handler runs meanwhile |

A call, `spawn`, `cancel`, `print`, `perform`, and the next value of a generator do not switch.
A `spawn` of a `send`, `recv`, `write` or `close` starts the operation at once, and gives the turn to
nobody. A cancellation is delivered at an `await` and at the end of a scope.

Ready Tasks run in the order in which they became ready. There is no other promise of fairness: a
Task that never reaches a switch keeps the thread.

## Toolchain and delivery gates

Libuv is a justified native C dependency: maintaining separate epoll, kqueue,
and IOCP reactors would multiply correctness and ownership risks. This SEP
does not add a Python dependency. Libuv is the system package, found through
`pkg-config libuv` with `-luv` as the fallback, and linked dynamically. It is
linked only when the program has `async fn main` or imports `std.files.io` or
`std.network.net`; other programs build without libuv headers. `sigil test` also
links it for a file with an async test, which runs like `async main`. A
synchronous `main` can still create, cancel, and drop cold Tasks, so the
fiber and executor sources are linked whenever any module uses async code;
without a wait backend the executor runs Tasks but no native operation. CI installs
`libuv1-dev`. A program that uses TLS also links OpenSSL ([SEP-072](072-tls.md)). Linux is the CI platform, macOS is best effort, and Windows is
deferred. `status: implemented` covers Linux; the gates below apply to a claim of
support for another platform. The build must locate, link, and package libuv on
all supported platforms. The current CLI selects `cl.exe` on Windows
but still passes Unix-style `-o`; native Windows support therefore requires
fixing its compile/link command before the platform can be claimed supported.

A platform is supported when CI runs parser/type tests and native programs on
it. Each platform must verify two Tasks
overlapping timers and TCP I/O, stdin/file/DNS completion, cancellation while
I/O is pending, shared awaiters, cleanup/ownership, no event-loop busy-spin,
and no Sigil Task execution on libuv worker threads. File tests must also
exercise special paths and replacement during opening, including between
check and open if a pre-check is used. The Windows gate cannot rely on
`UV_FS_O_NONBLOCK` or cancellation of a running worker. DNS cancellation tests
must let an in-flight worker complete without
resuming cancelled Task code or releasing frames or buffers before its callback.
CI must verify a clean program using `async fn main`, not merely that libuv
links. The Forgejo CI configuration currently runs only Ubuntu.

Delivery is phased. Phase 1: `io.sleep`, `read_line`, the TCP client, and
`resolve`. Phase 2: whole files, after a per-platform
safe-open proof. On Linux and macOS that proof is `open` with
`O_NONBLOCK | O_CLOEXEC`, then `fstat` and `S_ISREG`, then clearing
`O_NONBLOCK`.

Timeouts and racing Tasks are deferred. There is no timeout or `select`
primitive in this SEP. [SEP-068](068-time-limits.md) adds `time.timeout`.

Tests: `--run` has a 10 s timeout, so async tests that wait must use the
native test harness.

## Runtime ABI

The runtime ABI is internal and unstable. Only compiler-generated code and
the runtime call it; it is never exposed through FFI. It has three layers:

- `src/runtime/fiber/` (`fiber.h`): generic stackful coroutines, shared with
  SEP-041 generators. Each fiber has a 1 MiB stack from `mmap` with a guard
  page, committed lazily by the OS. The context switch is a small assembly
  routine for x86-64 System V and aarch64; other targets, Windows included,
  fail to compile with `#error`. ASan builds annotate every switch with
  `__sanitizer_start_switch_fiber` and `__sanitizer_finish_switch_fiber`.
  Functions: `sigil_fiber_new(entry, argument)`, `sigil_fiber_resume`,
  `sigil_fiber_suspend`, `sigil_fiber_current`, `sigil_fiber_is_finished`,
  `sigil_fiber_free`. Resuming a running fiber traps. A new fiber starts with
  the default floating-point control state (MXCSR and the x87 control word on
  x86-64), not its creator's, and keeps its own across switches. x86-64 CET
  shadow stacks are not supported by the custom switch. Linked Sigil programs
  never enable them: the llc object carries no SHSTK property, so the
  executable does not either.
- `src/runtime/tasks/executor.c` (`tasks.h`): the scheduler core. It does not
  include `uv.h`. Tasks are refcounted with plain counts and have the states
  cold, ready, running, waiting, done, and cancelled. A result is an opaque
  pointer plus the release callback given at creation. Functions:
  `sigil_task_new(body, env, release_env, release_result)`,
  `sigil_task_new_native(start, cancel, env, release_env, release_result)`,
  `sigil_task_retain`, `sigil_task_release`, `sigil_task_status`,
  `sigil_task_spawn`, `sigil_task_await(task, &result)` (returns 1 when the
  current Task is cancelled and must unwind), `sigil_task_cancel`,
  `sigil_task_scope_open`, `sigil_task_scope_close(scope, cancel_children)`,
  `sigil_task_run_main(main, &result)`, and for wait backends
  `sigil_task_complete(task, result)` and `sigil_task_set_wait_backend`.
  `sigil_task_set_eager(task)` makes a cold native Task start inside its
  `spawn` or first `await` instead of from the ready queue. An `await` of such a
  Task always suspends once, even when the operation finished at once, so a
  loop that retries a write after `Backpressure` does not starve the event
  loop.
  A started Task belongs to the innermost join scope of the Task that started
  it, or to the async `main` root scope.
- `src/runtime/tasks/uv_backend.c`: the libuv wait backend, compiled and
  linked with libuv only into programs that link libuv (see Toolchain and
  delivery gates). It registers itself with the executor on
  first use. `sigil_task_sleep(milliseconds, result)` returns a cold native Task that
  completes on a libuv timer; cancelling it stops the timer. The runtime takes any
  `uint64` and sleeps almost forever on huge ones.
- `src/runtime/std/files/io.c`: the natives that wait, `sigil_io_sleep_for(duration)` of
  `std.chrono.time` and `sigil_io_read_line()` of `std.files.io`, linked with the
  backend. Each returns a cold native Task whose result is a box with the
  layout the compiler gives to the Sigil type, so no Sigil wrapper or extra
  fiber is needed. The UTF-8 helpers are in `src/runtime/strings.c`.
- `src/runtime/std/network/net.c`: the natives of `std.network.net` that resolve and
  connect (`sigil_net_resolve`, `sigil_net_connect`). `streams/` next to it
  reads, writes and closes the connections (`sigil_stream_read`,
  `sigil_stream_write`, `sigil_stream_close`), and `sigil_stream_retain` and
  `sigil_stream_release` count aliases. `results.h` next to them
  has the result boxes it shares with `io.c`. Natives that return lists get the
  type operations of the element as their last argument. libuv gets one chunk
  of a write at a time, so a cancelled write stops at the next chunk. Stop
  callbacks and alias drops only start the native shutdown; the Tasks that it
  ends settle in the close callback, because another Task must not finish
  inside them. `sigil_uv_before_close` lets `streams/` close streams that are
  still open when the loop shuts down. Creating a stream sets `SIGPIPE` to
  ignored if the process has the default action. A DNS worker that already runs
  cannot be interrupted, so the exit waits for it.

## Implementation sequence

1. Land SEP-022 typed effects and resumable frames, with multi-shot tests and
   a hook to park/wake a one-shot Task; do not add libuv to this stage.
2. Land SEP-023 `Task[T]` typing, cold Task creation, `spawn`, `cancel`,
   `await`, async entry and lifetime tests on the C FIFO executor. The
   executor core, its join scopes, and libuv timers are done and tested
   with C harnesses.
3. Add client TCP, then stdin, file, and
   DNS operations. Map native errors into `IoError`/`NetError`; snapshot
   `io.write_bytes` input at scheduling and admitted `net.write` input at
    admission. Bound native queued chunks, stream a single oversized write
    without requiring user chunking,
   return `Backpressure` if admission is blocked by earlier writes, and
    release snapshots after completion or cancellation callbacks.
4. Fix CLI linking and package libuv, run the platform matrix, test real I/O
   overlap and cleanup, then promote the user guide and examples. The separate
   generator contract in SEP-041 is not a prerequisite for this executor.

## Alternatives considered

- Build three custom reactors. Rejected due to epoll/kqueue/IOCP portability
  and cancellation complexity.
- Run one OS thread per Task. Rejected: it violates the cooperative single
  Task-thread contract and complicates shared ownership.
- Make the executor a public type. Rejected: `async fn main`, `spawn`, and
  `await` cover the public lifecycle without premature scheduler APIs.

## Status

This design is implemented on Linux. The C runtime core exists:
fibers, the Task executor with join scopes, cancellation and deadlock
detection, and libuv timers. C harnesses in `tests/e2e/tasks/` cover it,
including ASan runs. Steps 1 and 2 of the implementation sequence are done:
SEP-023 code generation runs async Sigil programs on the executor, and the
CLI, the test runner, and the native test harness link the fiber and
executor sources when a module uses async code, and the libuv backend with
libuv only for `async main` and async tests. Native Sigil programs in
`tests/e2e/tasks/test_async_programs.py` cover scheduling, cancellation,
join scopes, deadlock, and async main under ASan.

`std.files.io` exports `read_line`, `read_bytes`, `read_text`, `write_bytes`,
`write_text`, `IoReason`, and `IoError`, and `async main` can return `Result[None, IoError]`. Native tests in
`tests/e2e/tasks/test_std_io.py` cover overlapping sleeps, cancellation, stdin,
and errors under ASan, and `tests/performance/` has a sleep fan-out.
[`21-async-await.sl`](../examples/04-expert/21-async-await.sl) runs end to end.

`std.network.net` exports `resolve`, `connect`, `read`, `write`, `close`, `NetReason`,
`NetError`, and `TcpStream`, and `async main` can return `Result[None, NetError]`, which
completes phase 1. Native tests in `tests/e2e/net/` run Sigil programs against
loopback servers under ASan, including the example of the
[user guide](../lang/04-expert/02-async.md), and
`tests/performance/test_native_net_throughput.py` bounds the cost of a
transfer. The program with `std.network.net` in `docs/examples/` is the server of SEP-064.

Future work, outside the Linux implementation:

- macOS and Windows CI runners, and Windows fibers.

SEP-022 and SEP-023 own the language syntax and Task type; SEP-013 owns import
resolution, and SEP-018 owns existing `Result` and `PipelineError` behavior.

Phase 2 is done on Linux. The four file functions run on a libuv
worker, which opens the path with `O_NONBLOCK | O_NOCTTY | O_CLOEXEC`, checks
the open descriptor with `fstat`, and only then clears `O_NONBLOCK`. A pipe
without a writer, a socket, or a device is `InvalidArgument` without waiting,
also when the path changes while it is opened. A write opens without
`O_TRUNC` and empties the file only after the check, so it never truncates a
device. A cancelled transfer stops at its next 64 MiB step; the worker frees
its copies in its callback on the loop thread. The worker shares the copying
and the reasons of `std.files.fs` ([SEP-056](056-files-and-io-buffers.md)), so a
program that runs the event loop also links the file runtime. Native tests in
`tests/e2e/tasks/test_std_io_files.py` cover the special paths, a path that
changes kind during the reads, snapshots, cancellation, and many transfers at
once, under ASan; [`21c-async-files.sl`](../examples/04-expert/21c-async-files.sl)
runs end to end.

## See also

- [Algebraic Effects](022-effects.md)
- [Async and Await](023-async-await.md)
- [Modules and Imports](013-modules.md)
- [Result and Try](018-result-and-try.md)
- [Generators and Yield](041-generators-and-yield.md)

## Revision history

### Update — 2026-12-28

- Linked the executor to async functions and its users in processes, files, networking
  and task groups.
