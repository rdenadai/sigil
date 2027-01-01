---
sep: 044
status: implemented
proposed: 2026-12-18
approved: 2026-12-18
implemented: 2026-12-23
superseded-by:
categories: [system, concurrency]
depends-on: [018, 040]
related: [045, 057]
---
# Child Processes and Shared Buffers

> **Status:** implemented on Linux: `std.system.process`, `std.system.shared`, and
> `File.is_terminal`. macOS is best effort and Windows is future work.

**Guide:** [Child Processes](../lang/04-expert/10-processes.md), [`std.system.process`](../lang/std/system/process.md), [Shared Memory](../lang/04-expert/11-shared-memory.md). **Example:** [`21d-child-processes.sl`](../examples/04-expert/21d-child-processes.sl), [`21e-shared-memory.sl`](../examples/04-expert/21e-shared-memory.sl).

## Motivation

A Sigil program cannot start another program, capture its output, or wait for
it. Scripts and build tools need this, and so does any program that delegates
work to an existing tool. The SEP-040 executor already owns a libuv loop, and
libuv already spawns processes, reaps them, and exposes their pipes as streams.
This SEP puts a small, typed API on top of it.

Processes share no heap, so they need a separate channel for bulk data and
coordination. POSIX shared memory gives two processes the same bytes with no
copy. This SEP adds `SharedBuffer`, a fixed-size byte buffer with typed views
and atomics, usable between processes by name. SEP-045 reuses the same type,
without a name, between workers of one process.

## Overview

```sigil
import std.formats.encoding as encoding
import std.system.process as process
from std.system.process import Pipe, ProcessError, Stdio

async fn main() -> Result[None, ProcessError]:
    let listed = try await process.run('ls', ['-l', '/tmp'])
    print(encoding.from_utf8_lossy(listed.stdout))
    print(process.success(listed.status))

    let child = try await process.start('cat', stdin=Stdio.Pipe, stdout=Stdio.Pipe)
    let input = process.stdin(child)
    if input is Pipe:
        try await process.write(input, encoding.utf8('ping'))
        try await process.close(input)
    let status = try await process.wait(child)
    return Ok(None)
```

## Standard library modules

All access goes through two imported `std` modules (SEP-042). Neither adds a
keyword or a global builtin.

| Module | File | Contents | Needs libuv |
|---|---|---|---|
| `std.system.process` | `src/std/system/process.sl` | `run`, `start`, `Child`, `Pipe`, `wait`, `kill`, pipe I/O, `id`, `exit` | yes |
| `std.system.shared` | `src/std/system/shared.sl` | `SharedBuffer`, typed views, atomics | no |

`SharedBuffer` lives in its own module because both this SEP and SEP-045 use
it, and because a program that only shares memory must not link libuv.

```sigil
import std.system.process as process
from std.system.process import Child, ProcessError, ProcessResult
import std.system.shared as shared
from std.system.shared import SharedBuffer
```

Calls are written qualified (`process.start(...)`). Importing the bare names
follows SEP-013 name rules like any import.

The function that starts a child is `start`, not `spawn`: `spawn` is the
builtin that starts a Task (SEP-023), and a module function of the same name
would hide it in `std.system.process` itself and in every program that imports it
bare.

Program arguments and environment variables of the running program are
`std.system.env.args()`, `std.system.env.get(name)` and `std.system.env.vars()` (SEP-057). This SEP
does not duplicate them.

### `src/std/system/process.sl`

Every function that waits returns a cold Task (SEP-040 convention). `Child`
and `Pipe` are compiler-owned opaque handle types, like `TcpStream`: no
fields, no public constructor, no `==`, print form, or hash. Like every
handle type, they may be stored in records, classes, and collections, and
captured by closures.

```sigil
module std.system.process

export enum ProcessReason:
    InvalidArgument
    NotFound
    PermissionDenied
    Closed
    Backpressure
    Other { errno: int32 }

export record ProcessError:
    reason: ProcessReason
    message: string

export enum Stdio:
    Inherit
    Pipe
    Null

# Exactly one field is set: `code` when the child exited, `signal` when a signal ended it.
export record ExitStatus:
    code: Option[int32] = None
    signal: Option[int32] = None

export record ProcessResult:
    status: ExitStatus
    stdout: list[byte]
    stderr: list[byte]

export const SIGHUP: int32 = 1
export const SIGINT: int32 = 2
export const SIGQUIT: int32 = 3
export const SIGKILL: int32 = 9
export const SIGTERM: int32 = 15

export fn start(program: string, args: list[string] = [], cwd: Option[string] = None, env: map[string, string] = {}, inherit_env: bool = true, stdin: Stdio = Stdio.Inherit, stdout: Stdio = Stdio.Inherit, stderr: Stdio = Stdio.Inherit, kill_on_drop: bool = false) -> Task[Result[Child, ProcessError]]:
    ...

export async fn run(program: string, args: list[string] = [], cwd: Option[string] = None, env: map[string, string] = {}, inherit_env: bool = true, input: Option[list[byte]] = None) -> Result[ProcessResult, ProcessError]:
    ...

export fn stdin(child: Child) -> Option[Pipe]:
    ...

export fn success(status: ExitStatus) -> bool:
    return (status.code ?? -1) == 0
```

`stdout` and `stderr` have the shape of `stdin`. The signal constants are the
ones with the same number on Linux and macOS. Other signals are passed as
plain numbers.

`start` and `run` take named parameters instead of an options record: the
three stdio modes are checked at compile time (below), and a check on a call
argument is simpler and more precise than one on a field of a record value.

Native table entries (SEP-042):

| Native | Signature | Visibility |
|---|---|---|
| `start_child` | `(program, args, cwd, has_cwd: int32, names: list[string], values: list[string], inherit_env: int32, stdin, stdout, stderr, kill_on_drop: int32) -> Task[Result[Child, ProcessError]]` | private |
| `child_pipe` | `(child: Child, index: int32) -> Result[Pipe, ProcessError]` | private |
| `read_all` | `(pipe: Pipe) -> Task[Result[list[byte], ProcessError]]` | private |
| `wait` | `(child: Child) -> Task[Result[ExitStatus, ProcessError]]` | export |
| `kill` | `(child: Child, signal: int32) -> Result[None, ProcessError]` | export |
| `pid` | `(child: Child) -> int32` | export |
| `read` | `(pipe: Pipe, count: int32) -> Task[Result[Option[list[byte]], ProcessError]]` | export |
| `write` | `(pipe: Pipe, data: list[byte]) -> Task[Result[None, ProcessError]]` | export |
| `close` | `(pipe: Pipe) -> Task[Result[None, ProcessError]]` | export |
| `id` | `() -> int32` | export |
| `exit` | `(code: int32) -> None` | export |

`start`, `run`, `stdin`, `stdout`, `stderr`, and `success` are Sigil code. A C
function cannot take an `Option` or a `map` argument, so `start` passes the
working directory as a string plus a flag, the environment as two lists, and
booleans as `int32`. None of these natives carries an effect (SEP-040
decision 1).

### `src/std/system/shared.sl`

`SharedBuffer` is a compiler-owned opaque handle type with the same rules as
`Child`. Every function below is a native entry; the module's Sigil code is
only the error record. None of them carries the `Blocking` effect, so async
code may call them: they work on memory and never wait for another process.

```sigil
module std.system.shared

export enum SharedReason:
    InvalidArgument
    NotFound
    AlreadyExists
    PermissionDenied
    Other { errno: int32 }

export record SharedError:
    reason: SharedReason
    message: string
```

| Native | Signature |
|---|---|
| `create` | `(name: string, size: int64) -> Result[SharedBuffer, SharedError]` |
| `open` | `(name: string) -> Result[SharedBuffer, SharedError]` |
| `unlink` | `(name: string) -> Result[None, SharedError]` |
| `allocate` | `(size: int64) -> Result[SharedBuffer, SharedError]` (anonymous; SEP-045) |
| `size` | `(buffer: SharedBuffer) -> int64` |
| `get_u8` / `set_u8` | `(buffer, offset: int64) -> byte` / `(buffer, offset: int64, value: byte) -> None` |
| `get_i32` / `set_i32` | same shape with `int32` |
| `get_i64` / `set_i64` | same shape with `int64` |
| `get_f64` / `set_f64` | same shape with `float64` |
| `read_bytes` | `(buffer, offset: int64, count: int64) -> list[byte]` |
| `write_bytes` | `(buffer, offset: int64, data: list[byte]) -> None` |
| `atomic_load_i32` / `atomic_load_i64` | `(buffer, offset: int64) -> int32` / `int64` |
| `atomic_store_i32` / `atomic_store_i64` | `(buffer, offset: int64, value) -> None` |
| `atomic_add_i32` / `atomic_add_i64` | `(buffer, offset: int64, delta) -> int32` / `int64`, the previous value |
| `compare_exchange_i32` / `compare_exchange_i64` | `(buffer, offset: int64, expected, desired) -> int32` / `int64`, the previous value |

## Semantics: `std.system.process`

### Starting a child

`process.start(program, args, ...)` starts `program` with `args` as
`argv[1..]`; `argv[0]` is `program`. There is no shell. A `program` without
`/` is searched in `PATH`: the child's `PATH` when `env` sets one or
`inherit_env` is false, otherwise the parent's; without any `PATH`,
`/usr/bin:/bin`. Like Go's `os/exec`, the search skips empty and relative
`PATH` entries, so a bare name never resolves to the current directory or to
a path that depends on it. The runtime resolves the path itself before
`uv_spawn`, so the rule does not depend on the libuv version. A `program`
that contains `/` is not searched; when `cwd` is set, a relative one such as
`./tool` names a file in the child's working directory, because the child
changes directory before it runs the program. A candidate must be a regular
file that the user may execute; one that exists but may not be executed gives
`PermissionDenied` when no later folder has the program.

- `cwd`: the child's working directory; `None` keeps the parent's.
- Environment: `inherit_env = true` starts from the parent's environment and
  then applies `env`, which replaces variables of the same name (extend);
  `inherit_env = false` uses exactly `env` (replace).
- `stdin`, `stdout`, `stderr`: each is `Stdio.Inherit`, `Stdio.Pipe`, or `Stdio.Null`
  (`/dev/null`).
- `kill_on_drop`: when no value and no Task of `wait` names the `Child` any
  more and the child still runs, the runtime sends `SIGKILL`. Default `false`.

Strings with an embedded NUL in `program`, `args`, `cwd`, or `env`, an empty
`program` or `cwd`, and an `env` name that is empty or contains `=` are
`Err(InvalidArgument)`. Like every SEP-040 argument check, this happens at
run time, also for constants.

The returned Task is cold: the child starts when the Task is first awaited or
spawned, and the Task completes when `uv_spawn` returns. A failed `exec` is an
error of that Task (`NotFound`, `PermissionDenied`), not a child that exits
with 127. A missing working directory is `NotFound` too. Every file
descriptor the runtime opens is close-on-exec, so the child inherits only its
three standard streams.

Before it starts a child, the runtime flushes the C buffers of `stdout` and
`stderr`. A child that shares the terminal or the parent's pipe then prints
after what the program printed before the call, not before it.

### Exit status and waiting

`process.wait(child)` completes when the child ends. `ExitStatus` has exactly
one field set: `code` when the child exited, `signal` when a signal ended it.
The status is sticky: later `wait` calls return it again, and several
awaiters share one result. Cancelling an awaiter removes only that awaiter
(SEP-023). `process.success(status)` is true when the child exited with code
0. `wait` never fails today; its `Result` keeps the shape of every other
waiting native.

`process.kill(child, signal)` sends a signal. After the runtime has reaped
the child it is a no-op returning `Ok(None)`: the pid may already belong to
another process, so the runtime never signals a reaped pid. A signal number
outside `1..64` is `Err(InvalidArgument)`. `process.pid(child)` returns the
OS pid, which stays readable after exit.

### Pipes

`process.stdin(child)` returns the `Pipe` when `stdin` was `Stdio.Pipe`, and
`None` otherwise; the same for `stdout` and `stderr`. Repeated calls return
aliases of one `Pipe`. A program tests the `Option` with `is Pipe`, `is None`,
or `??`.

`read`, `write`, and `close` on a `Pipe` follow the SEP-040 `TcpStream`
contract word for word, with `ProcessError` in place of `NetError`: FIFO
reads and writes, sticky EOF as `Ok(None)`, partial reads, write snapshots
taken at admission, bounded native queues with `Backpressure`, close that
drains accepted writes, and implicit close when the last alias drops, a Task
that uses the pipe included. Writing to a pipe
whose reader is gone is `Err(Closed)`. A read on the stdin pipe, or a write on
the stdout or stderr pipe, is `Err(InvalidArgument)`.

The `Child` holds an alias of each of its pipes until its own last alias is
released. Dropping the `Child` therefore closes the pipes that the program no
longer names: the child sees the end of its input, and a write to an output
pipe nobody reads fails in the child instead of blocking it forever. A Task of
`wait` does not keep the pipes open: it has no use for them, and a child that
waits for the end of its input would never exit.

### `run`

`process.run(program, args, ...)` starts the child with `stdout=Stdio.Pipe`
and `stderr=Stdio.Pipe`, reads both concurrently, waits for the child, and
returns a `ProcessResult`. When `input` holds a list, stdin is a pipe that
receives those bytes and is then closed; with `None`
stdin is `Stdio.Null`, so a captured child cannot block on the parent's terminal.
A child that exits without reading all of its input is not an error of `run`.
`run` always sets `kill_on_drop`: cancelling the `run` Task kills the child
with `SIGKILL`, reaps it, and releases the pipes.

A child that exits non-zero is still `Ok`; inspect `result.status`.
`Err` means the child could not be started or its pipes failed. To read the
output as text, use `encoding.from_utf8_lossy(result.stdout)` ([SEP-062](062-binary-and-text-encodings.md)), which replaces
bytes that are not UTF-8.

`run` reads each stream to its end, so a child that leaves a background
process holding its stdout or stderr open makes `run` wait for that process
too, as in other languages.

### Lifetime and program exit

No child is ever left a zombie. The runtime holds every child internally
until libuv reports its exit, even after the last alias is gone, and
then reaps it.

When `async main` finishes (normally, with an error, or cancelled), the
executor sends `SIGKILL` to every child that is still running and waits for
its exit callback before the loop closes. Waiting for an external program
that may never end would hang the exit silently; code that wants a graceful
stop calls `process.kill(child, process.SIGTERM)` and then awaits `wait`.
The executor joins spawned Tasks before it kills children, so a spawned Task
that still awaits `wait` (or `run`) keeps the program alive until that child
exits. Detached children (daemons) are not supported in this SEP.

`run` collects all of `stdout` and `stderr` in memory, without a cap; a
child that writes without end grows the program's memory until it ends.
Use `start` with pipes to read a large or endless output in chunks.

Only async code can start a child, because `start` returns a Task. A
synchronous `main` can still call `process.id()` and `process.exit(code)`.

### Current process and exit status

`process.id()` returns the pid of the running process.

A program sets its exit status in one of two ways:

- `main` returns it: `fn main() -> int32` or `async fn main() -> int32`, or a
  `Result` whose `Err` exits with status 1 (SEP-007, SEP-018, SEP-023). The
  status takes effect after every `finally` block has run, the Tasks of
  `async main` have been joined, and the event loop has closed. This is the
  form to use when cleanup matters.
- `process.exit(code)` ends the process at once, from any function, sync or
  async. It flushes every C output stream (`print`, `io.stdout()`,
  `io.stderr()`, and open files, whose buffered bytes reach the system but are
  not synced to disk), sends `SIGKILL` to every running child, and calls
  `_exit(code)`. It does not run `finally` blocks, deliver cancellation to
  pending Tasks, join workers, or wait for pending I/O. The OS keeps the low 8
  bits of `code`, so `process.exit(259)` exits with status 3.

`process.exit` returns `None` in the type system; the analyzer does not treat
the call as the end of a function, so a function that must return a value
still needs its `return`. The C function is declared `_Noreturn`.

### Terminals

Issue #214 asked for a way to know whether a standard stream is a terminal,
for example to decide whether to print colors or a progress bar. It is a
method of `File` in `std.files.io` (SEP-056), not part of `std.system.process`:

```sigil
import std.files.io as io

fn main() -> None:
    if io.stdout().is_terminal():
        print('interactive')
```

`file.is_terminal()` returns a plain `bool`: true when the file is open and
its descriptor is a terminal (`isatty`), false for regular files, pipes,
`/dev/null`, and closed files. It does not carry `Blocking`, so async code may
call it. Terminal size, colors, and raw mode are not included; a program
reads `NO_COLOR` or `TERM` with `std.system.env.get` (SEP-057).

### No shell

There is no `process.shell(command)`. A shell string mixes data and code:
any interpolated value can inject commands, and quoting rules differ between
`sh`, `bash`, and `cmd.exe`. A list of arguments has no such failure mode.
A program that wants a shell writes it explicitly:
`process.run('sh', ['-c', script])`, which makes the shell visible in the
source.

## Semantics: `std.system.shared`

### Creating and opening

`shared.create(name, size)` creates a new named buffer of `size` bytes,
filled with zeros, and maps it. It fails with `AlreadyExists` if the name is
taken. The memory is reserved at once, so a system without room for it gives
`Err(Other)` here, not a failure at some later write; a `create` that
fails leaves no name behind. `shared.open(name)` maps an existing buffer at its
current size, which stays the size of that handle.
`shared.unlink(name)` removes the name; mappings already open stay valid until
released. Names are 1 to 30 characters from `[A-Za-z0-9_.-]`; the runtime
adds the leading `/` (macOS limits names to 31 bytes including it). Any other
name, `.` and `..`, and `size < 1`, is `Err(InvalidArgument)`.

Names are common to every user of the machine, and any of them can take a name
first. So a buffer is created with mode 0600, `create` never uses an object
that exists, and `open` returns `Err(PermissionDenied)` for an object that
belongs to another user, whatever its mode: its bytes would be that user's.
An object whose size is still 0 is `Err(NotFound)`: its creator has made the
name but not yet the memory, so a program that retries `open` until the
buffer is there needs only one code.

`shared.allocate(size)` maps an anonymous zero-filled buffer with no name. It
can be shared only with SEP-045 workers of the same process.

### Views

All offsets are byte offsets. An access of `n` bytes at `offset` requires
`0 <= offset` and `offset + n <= size(buffer)`; otherwise the program traps:
it prints the message to stderr and exits with status 1, like an index outside
a list.

```text
Runtime error: shared buffer: offset 12 out of range for a 4-byte access in a 8-byte buffer
```

`read_bytes` with a negative `count` traps with `shared buffer: count -1 is
negative`. An access of 0 bytes may start at the very end.

Byte order is the platform's (little-endian on every supported target).
Plain `get_*` / `set_*` may be unaligned. They have no ordering guarantee:
a concurrent plain write to the same bytes may be observed partially. The
runtime implements aligned plain accesses as relaxed atomics and unaligned
ones byte by byte, so a race is never undefined behavior in the runtime, only
a possibly torn value in the program. `read_bytes` and `write_bytes` copy
aligned words of 8 bytes, and single bytes at the ends.

Another process of the same user can make the object smaller with
`ftruncate`, or can create it without reserving its memory. The system then
raises `SIGBUS` at an access to a page that is gone. The runtime installs a
handler with the first named buffer. For an address in one of its mappings it
prints `Runtime error: shared buffer: its memory is gone: another process made
it smaller, or the system has no shared memory left` and exits with status 1.
Any other `SIGBUS` goes to the action from before.

### Atomics

`atomic_*` and `compare_exchange_*` are sequentially consistent. Their offset
must be aligned to the access size (4 or 8); a misaligned offset traps with
`shared buffer: offset 6 is not aligned for a 4-byte atomic`. The range is
checked first. An atomic also orders plain accesses: data
written before an `atomic_store` is visible after the `atomic_load` that reads
the stored value. That is the whole order: a load that finds another value orders nothing, and
a `compare_exchange` that fails is only a load. `atomic_add` wraps on overflow, like the C atomics it lowers
to, and returns the previous value. `compare_exchange` stores `desired` only when the current value equals
`expected`, and returns the value it found; the exchange succeeded when that
value equals `expected`.

Atomics on a shared mapping are lock-free on x86-64 and aarch64 for 4 and 8
bytes, so they work across processes. The runtime asserts
`__atomic_always_lock_free` for both sizes at build time.

`wait` / `notify` (futex style) are deferred. A blocking wait would stall the
SEP-040 event loop; an async wait needs a libuv worker thread per waiter,
which the default pool of four can exhaust. Processes coordinate with atomics
plus `time.sleep`, or through pipes; workers use SEP-045 channels.

### Only flat data

A `SharedBuffer` holds bytes, not Sigil values. A heap value is a pointer
into one process's address space; the same address means nothing in another
process, and its refcount would be changed by two processes without
synchronization. So only flat data is shared: numbers written at offsets, or
bytes produced by encoding. Python's `multiprocessing.shared_memory` and
JavaScript's `SharedArrayBuffer` make the same choice. Structured values
cross a process boundary as bytes through pipes.

### Lifetime

A `SharedBuffer` handle is refcounted like other handles. It points to a
native block holding the mapping, its size, and an atomic count of handles
across all runtimes of the process (SEP-045 workers). The mapping is
`munmap`ed when that count reaches zero. Releasing a mapping never removes
its name; only `shared.unlink` does. A name not unlinked outlives the
program, as POSIX specifies. That includes a program that traps, calls
`process.exit`, or is killed: the system unmaps its memory, and the name stays.

There is no `close`. An early close would leave aliases without memory and need
a check and an error for them; a program that wants the memory back early
lets go of its last reference.

A `SharedBuffer` reachable through a frozen value stays writable: freezing
applies to Sigil heap values, and the buffer's bytes are not one.

## Errors

`ProcessError` and `SharedError` are plain records with a `reason` and a
`message` ([SEP-061](061-errors-of-the-standard-library.md)).
A failure of the system without a name there is `Other { errno }`. Out-of-range and
misaligned `SharedBuffer` accesses are traps, not `Err`: they are programming
errors, and a `Result` on every `get_i64` would defeat the purpose of the
type. Allocation failure stays process-level (SEP-018).

`async main` may return `Result[None, ProcessError]` and
`Result[None, SharedError]`; `main` may return `Result[None, SharedError]`.
At that boundary an `Err` prints `process error [NotFound]: message` or
`shared error [NotFound]: message` to stderr and exits with status 1, as SEP-040
does for `IoError`. SEP-023's list of `main` return types gains these when
this SEP is implemented. Types are matched by `std` module identity, not by
record name.

`E0347`-`E0349` stay reserved for this SEP. An invalid argument is a
run-time `Err` (SEP-040 decision), and every type check is an ordinary E0300 /
E0307 signature mismatch.

## Runtime and ABI notes

- Location: `src/runtime/std/system/process.c` (children, over libuv),
  `src/runtime/std/network/streams/` (the stream code that `std.network.net` and pipes
  share), and `src/runtime/std/system/shared.c` (POSIX only). All are
  internal; nothing is exposed through SEP-038 FFI.
- Spawning uses `uv_spawn` on the SEP-040 loop without
  `UV_PROCESS_DETACHED`. The child record has user aliases plus internal
  holds (the process handle until its close callback, and each pending
  `wait`), released on the loop thread.
- Pipes are `uv_pipe_t` and use the `TcpStream` stream code of SEP-040 (read
  queue, write admission, chunk queue, close), written once over
  `uv_stream_t`. `Pipe` and `TcpStream` share the runtime type
  `sigil_stream`; a pipe knows its direction and maps libuv errors to
  the reasons of `ProcessError`. `read_all` is a reader that stays first in the queue
  and collects until the end of the stream.
- The runtime ignores `SIGPIPE` (`SIG_IGN`) once, when the first stream is
  created, so a write to a closed pipe returns `EPIPE` (`Closed`) instead of
  killing the program. libuv resets signal dispositions in the child.
- `sigil_uv_before_close` keeps one callback for the streams and one for the
  children, so both close at the end of `async main`.
- `SharedBuffer` uses `shm_open(O_CREAT | O_EXCL | O_RDWR, 0600)`, which makes
  the descriptor close-on-exec itself, `posix_fallocate` on Linux and
  `ftruncate` elsewhere, `mmap(MAP_SHARED)`, and closes the descriptor right
  after mapping. `open` reads the owner and the size with `fstat`. `allocate`
  uses `mmap(MAP_SHARED | MAP_ANONYMOUS)`.
- A handle is a small object with the count of its runtime, and points to the
  block with the mapping and the atomic count. A SEP-045 worker that receives a
  buffer gets a new handle to the same block.
- Views and atomics lower to direct calls of small C functions
  (`sigil_shared_get_i64`, ...) that do the bounds check and the access.
  They are leaf calls with no refcount traffic.
- Linking: importing `std.system.process` links libuv, like `std.network.net`. Importing
  `std.system.shared` links no libuv; on Linux it adds `-lrt` (a stub on glibc 2.34
  and later, required before). macOS needs no flag. A static library
  (SEP-038) leaves `-lrt` to the C program, as it does `-luv`.
- Platforms: Linux in CI, macOS best effort, Windows deferred, as SEP-040
  decided. On Windows, `uv_spawn` would work but signals, `shm_open`, and the
  `ExitStatus.signal` field need their own design.

## Ownership and safety

- `start` copies `program`, `args`, `cwd`, and `env` into C strings when it
  is called, so later changes to those values do not reach the child, and no
  Sigil value is touched off the loop thread.
- Pipe writes snapshot their input at admission (SEP-040 decision 7): the
  caller's list is never read after the write is admitted.
- `ProcessResult.stdout` and `stderr` are built on the loop thread from
  native buffers.
- The child record outlives every user alias until its exit callback, so a
  callback never sees freed memory, and a reaped pid is never signalled.
- The list of running children has a lock, since SEP-045 workers can start
  children too. `process.exit` ends the children of every worker.
- `SharedBuffer` handles have non-atomic refcounts like every Sigil value;
  only the native block's cross-runtime count is atomic.

## Performance

Targets hold on the Linux CI runner and are deliberately loose; they catch
order-of-magnitude regressions, not noise. Tests live in
`tests/performance/test_process_performance.py`, marked `e2e` and
`performance` with `E2E_SKIP`, and compile through `compile_program` from
`tests/e2e/native_harness.py`. Each measures wall time with
`time.perf_counter()` around `subprocess.run` of the compiled program, with a
30 s subprocess timeout.

| Test | Workload | Assertion |
|---|---|---|
| start and wait | `await process.wait(child)` on `true`, 200 times in sequence | exit codes all 0; under 2.0 s |
| `run` capture | `process.run('head', ['-c', '16777216', '/dev/zero'])` | 16 MiB in `stdout`; under 1.0 s |
| cancel cleanup | cancel 50 `run` Tasks of `sleep 30` | program ends under 2.0 s |
| atomics across processes | parent creates a buffer, starts 2 child programs that each do 1,000,000 `atomic_add_i64` on offset 0 | final value exactly 2,000,000; under 3.0 s |
| view throughput | 10,000,000 `set_i64` + `get_i64` in a loop | under 1.0 s |

The last two belong to stage 2. Their child programs are compiled from
generated source with the buffer name written in, or read it with
`std.system.env.args()`.

## Implementation stages

Each stage is one pull request with its tests.

1. **`std.system.process` modules and native table.** `src/std/system/process.sl` with its
   records, constants, and Sigil functions, the native table entries, the
   and the opaque types `Child` and `Pipe`. Tests:
   imports, signatures, defaults, `--check` on usage, opaque-type rules.
2. **`std.system.shared`.** `src/std/system/shared.sl`, the opaque type `SharedBuffer`, the
   C runtime and lowering for create, open, unlink, allocate, views, bounds
   and alignment traps, atomics. Tests: native programs for every function
   and trap message; two-process atomic counter; the view-throughput
   performance test.
3. **Start and wait.** `start_child`, `wait`, `kill`, `pid`, `id`, exit
   status, argument validation, PATH resolution, kill-and-reap at `main`
   exit, `kill_on_drop`. Tests: native programs under AddressSanitizer for
   every error code, signals, and the zombie check; the start-and-wait
   performance test.
4. **Pipes and `run`.** The SEP-040 stream code over `uv_stream_t`, `Pipe`
   I/O, `run`, `SIGPIPE` handling. Tests: EOF, direction, close, large output
   on both streams, input, descriptor leaks, cancel cleanup; the `run` and
   cancel performance tests.
5. **`exit`, terminals, and `main` boundaries.** `process.exit`,
   `File.is_terminal`, `ProcessError` and `SharedError` at `main`. Tests:
   output flushed before exit, children killed, exit status, a terminal
   against a pipe.
6. **Documentation.** `docs/lang/` page and runnable `docs/examples/`
   programs.

Stage 2 does not depend on SEP-023 codegen and can land at any time.

## Status

Implemented on Linux, 2026-12-23, with native tests under AddressSanitizer in
`tests/e2e/process/` and `tests/e2e/shared/`, and performance tests in
`tests/performance/test_process_performance.py`:

- stage 1: `std.system.process`, `Child`, and `Pipe`;
- stage 2: `std.system.shared`, `SharedBuffer`, `SharedError` at `main` and
  `async main`;
- stage 3: `start`, `wait`, `kill`, `pid`, `id`, PATH resolution, argument
  checks, `kill_on_drop`, kill and reap at the end of `async main`;
- stage 4: pipes over the shared stream code, `run`, `SIGPIPE`;
- stage 5: `process.exit`, `File.is_terminal`, `ProcessError` at `async main`;
- stage 6: the guide pages `docs/lang/04-expert/10-processes.md` and
  `11-shared-memory.md`, with the examples `21d-child-processes.sl` and
  `21e-shared-memory.sl` in `docs/examples/04-expert/`.

Future work: macOS verification, and Windows.

## Alternatives considered

- **`process.shell(command)`.** Rejected; see "No shell".
- **`process.spawn`.** Rejected: it would hide the `spawn` builtin of
  SEP-023 in every program that imports it bare, and in `std.system.process`, whose
  `run` needs that builtin.
- **An `Options` record.** Rejected: named parameters with defaults give the
  same call sites (`process.start('ls', cwd='/', stdout=Stdio.Pipe)`) without
  one more type.
- **A text for each stream, `stdout='pipe'`.** The first version, from before
  Sigil had enums. It needed an error of its own, `E0346`, a literal at each
  call, and a second check when the program ran. The enum needs none of these (#561).
- **Methods on `Child` (`child.wait()`).** Rejected for consistency with
  `TcpStream`: compiler-owned handles expose module functions, and SEP-042
  native entries are module functions.
- **Kill on drop by default.** Rejected: dropping a `Child` while reading its
  pipe would kill it unexpectedly. Opt in with `kill_on_drop`; `run` does.
- **Wait for live children at `main` exit (Node).** Rejected: an external
  program can hang the exit with no trace in the source.
- **`process.exit` that unwinds (runs `finally`, joins Tasks).** Rejected:
  returning a status from `main` already does that; `exit` is the escape
  hatch for code that cannot return, as in C and Python's `os._exit`.
- **`io.is_terminal(file)` as a function.** Rejected for a method of `File`:
  every other question about an open file is a method.
- **`IoError` for process failures.** Rejected: it has no `Backpressure`
  code, and one error type per module keeps `try` simple.
- **Typed stdio modes (enum or union).** Rejected for now: enums are not
  implemented, and a union of three empty records costs more than a checked
  literal. When enums land, the literals can become their cases.
- **`SharedBuffer` inside `std.system.process`.** Rejected: workers would import a
  module that links libuv just to share memory.
- **`ftruncate` without reserving the memory.** Rejected on Linux: `/dev/shm`
  is often small in a container, and a full one would end the program at some
  write long after `create` succeeded.
- **Sharing a buffer between users.** Not supported: it needs a mode, a group,
  and a way to say whom to trust. Such programs can use a socket.
- **Sharing Sigil values in shared memory.** Rejected: heap pointers and
  refcounts are per process.

## Deferred by decision

No open questions remain. Deferred: `wait`/`notify` on `SharedBuffer`, detached
children, process groups and pseudo-terminals, terminal size and modes,
Windows.

## See also

- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Async and Await](023-async-await.md)
- [Standard Library Modules](042-standard-library-modules.md)
- [Files, Paths, and I/O Buffers](056-files-and-io-buffers.md)
- [Program Arguments and Environment](057-program-arguments-and-environment.md)
- [Workers and Isolates](045-workers-and-isolates.md)
- [Result and Try](018-result-and-try.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded error propagation and executor requirements for child processes. Linked
  workers and environment access.

### Update — 2026-12-30

- Renamed the section of deferred work.
