---
sep: 044
status: accepted
proposed: 2026-12-18
approved: 2026-12-18
implemented:
superseded-by:
---
# Child Processes and Shared Buffers

> **Status:** accepted. Design only; nothing is implemented. Depends on the
> SEP-040 executor and SEP-023 Tasks for `std.process`; `std.shared` has no
> such dependency.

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

## Standard library modules

All access goes through two imported `std` modules (SEP-042). Neither adds a
keyword or a global builtin.

| Module | File | Contents | Needs libuv |
|---|---|---|---|
| `std.process` | `src/std/process.sl` | `run`, `spawn`, `Child`, `Pipe`, `wait`, `kill`, pipe I/O, `id`, `exit` | yes |
| `std.shared` | `src/std/shared.sl` | `SharedBuffer`, typed views, atomics | no |

`SharedBuffer` lives in its own module because both this SEP and SEP-045 use
it, and because a program that only shares memory must not link libuv.

```sigil
import std.process as process
from std.process import Child, ProcessError, ProcessResult
import std.shared as shared
from std.shared import SharedBuffer
```

Calls are written qualified (`process.spawn(...)`). Importing the bare names
`spawn` or `exit` follows SEP-013 name rules like any import; this SEP does not
change them.

### `src/std/process.sl`

Every function that waits returns a cold Task (SEP-040 convention). `Child`
and `Pipe` are compiler-owned opaque handle types, like `TcpStream`: no
fields, no public constructor, no `==`, print form, or hash. They may be
stored in collections and captured by closures; records reject them, as
SEP-016 rejects every handle type.

```sigil
module std.process

export record ProcessError:
    code: string
    message: string

export record ExitStatus:
    code: Option[int32] = None      # exit code when the child exited
    signal: Option[int32] = None    # signal number when a signal ended it

export record ProcessResult:
    status: ExitStatus
    stdout: list[byte]
    stderr: list[byte]

export record Options:
    cwd: Option[string] = None
    env: map[string, string] = {}
    inherit_env: bool = true
    kill_on_drop: bool = false

export record Stdio:
    stdin: string = 'inherit'       # 'inherit' | 'pipe' | 'null'
    stdout: string = 'inherit'
    stderr: string = 'inherit'

export const SIGHUP: int32 = 1
export const SIGINT: int32 = 2
export const SIGQUIT: int32 = 3
export const SIGKILL: int32 = 9
export const SIGTERM: int32 = 15

export fn spawn(program: string, args: list[string], options: Options = Options(), stdio: Stdio = Stdio()) -> Task[Result[Child, ProcessError]]:
    return spawn_child(program, args, options, stdio)

export async fn run(program: string, args: list[string], options: Options = Options(), input: Option[list[byte]] = None) -> Result[ProcessResult, ProcessError]:
    # Sketch. Captures both streams concurrently so a full pipe cannot
    # deadlock the child; feeds `input` and closes stdin; kills the child if
    # this Task is cancelled (kill_on_drop).
    ...

export fn success(status: ExitStatus) -> bool:
    return status.code == Some(0)
```

The signal constants are the ones with the same number on Linux and macOS.
Other signals are passed as plain numbers.

Native table entries (SEP-042). `private` entries are visible only inside
`process.sl`; the Sigil wrappers above add defaults, which natives cannot
have:

| Native | Signature | Visibility |
|---|---|---|
| `spawn_child` | `(program: string, args: list[string], options: Options, stdio: Stdio) -> Task[Result[Child, ProcessError]]` | private |
| `wait` | `(child: Child) -> Task[Result[ExitStatus, ProcessError]]` | export |
| `kill` | `(child: Child, signal: int32) -> Result[None, ProcessError]` | export |
| `pid` | `(child: Child) -> int32` | export |
| `stdin`, `stdout`, `stderr` | `(child: Child) -> Option[Pipe]` | export |
| `read` | `(pipe: Pipe, count: int32) -> Task[Result[Option[list[byte]], ProcessError]]` | export |
| `write` | `(pipe: Pipe, data: list[byte]) -> Task[Result[None, ProcessError]]` | export |
| `close` | `(pipe: Pipe) -> Task[Result[None, ProcessError]]` | export |
| `id` | `() -> int32` | export |
| `exit` | `(code: int32) -> None` | export |

`run` and `success` are Sigil code. `run` uses a private Sigil helper
`read_all(pipe) -> Task[Result[list[byte], ProcessError]]` over `read`.

This SEP amends SEP-042 in one point: a native table entry may be `private`,
so a module can wrap it with defaults without exporting a second name.

### `src/std/shared.sl`

`SharedBuffer` is a compiler-owned opaque handle type with the same rules as
`Child`. Every function below is a native entry; the module's Sigil code is
only the error record.

```sigil
module std.shared

export record SharedError:
    code: string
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

## Semantics: `std.process`

### Starting a child

`process.spawn(program, args, options, stdio)` starts `program` with
`args` as `argv[1..]`; `argv[0]` is `program`. There is no shell. A `program`
without `/` is searched in `PATH`: the child's `PATH` when `options.env` sets
one, otherwise the parent's. The runtime resolves the path itself before
`uv_spawn`, so the rule does not depend on the libuv version.

- `cwd`: the child's working directory; `None` keeps the parent's.
- Environment: `inherit_env = true` starts from the parent's environment and
  then applies `env` (extend); `inherit_env = false` uses exactly `env`
  (replace). The default inherits everything.
- `stdio`: each stream is `'inherit'`, `'pipe'`, or `'null'` (`/dev/null`).
  Any other string is `Err(invalid_argument)`.
- `kill_on_drop`: when the last user alias of the `Child` is released while
  the child still runs, the runtime sends `SIGKILL`. Default `false`.

Strings with an embedded NUL in `program`, `args`, `cwd`, or `env`, an empty
`program`, and an `env` key that is empty or contains `=` are
`Err(invalid_argument)`. Like every SEP-040 argument check, this happens at
run time, also for constants.

The returned Task completes when `uv_spawn` returns. A failed `exec` is an
error of that Task (`not_found`, `permission_denied`), not a child that exits
with 127. Every file descriptor the runtime opens is close-on-exec, so the
child inherits only its three standard streams.

### Exit status and waiting

`process.wait(child)` completes when the child ends. `ExitStatus` has exactly
one field set: `code` when the child exited, `signal` when a signal ended it.
The status is sticky: later `wait` calls return it again, and several
awaiters share one result. Cancelling an awaiter removes only that awaiter
(SEP-023).

`process.kill(child, signal)` sends a signal. After the runtime has reaped
the child it is a no-op returning `Ok(None)`: the pid may already belong to
another process, so the runtime never signals a reaped pid. A signal number
outside `1..64` is `Err(invalid_argument)`. `process.pid(child)` returns the
OS pid, which stays readable after exit.

### Pipes

`process.stdin(child)` returns `Some(pipe)` when `stdin` was `'pipe'`, and
`None` otherwise; the same for `stdout` and `stderr`. Repeated calls return
aliases of one `Pipe`.

`read`, `write`, and `close` on a `Pipe` follow the SEP-040 `TcpStream`
contract word for word, with `ProcessError` in place of `NetError`: FIFO
reads and writes, sticky EOF as `Ok(None)`, partial reads, write snapshots
taken at admission, bounded native queues with `backpressure`, close that
drains accepted writes, implicit close when the last user alias drops, and
the two-count model (user aliases and internal holds). Writing to a pipe
whose reader is gone is `Err(closed)`. A read on a write end, or a write on a
read end, is `Err(invalid_argument)`.

### `run`

`process.run(program, args, options, input)` spawns with
`stdout = 'pipe'` and `stderr = 'pipe'`, reads both concurrently, waits for
the child, and returns a `ProcessResult`. With `input = Some(data)` stdin is a
pipe that receives `data` and is then closed; with `None` stdin is `'null'`,
so a captured child cannot block on the parent's terminal. `run` always sets
`kill_on_drop`: cancelling the `run` Task kills the child with `SIGKILL`,
reaps it, and releases the pipes.

A child that exits non-zero is still `Ok`; inspect `result.status`.
`Err` means the child could not be started or its pipes failed.

### Lifetime and program exit

No child is ever left a zombie. The runtime holds every child internally
until libuv reports its exit, even after the last user alias is gone, and
then reaps it.

When `async main` finishes (normally, with an error, or cancelled), the
executor sends `SIGKILL` to every child that is still running and waits for
its exit callback before the loop closes. Waiting for an external program
that may never end would hang the exit silently; code that wants a graceful
stop calls `process.kill(child, process.SIGTERM)` and then awaits `wait`.
Detached children (daemons) are not supported in this SEP.

### Current process

`process.id()` returns the pid of the running process.

`process.exit(code)` ends the process at once from any function and any
thread (including SEP-045 workers). It flushes `stdout` and `stderr`, sends
`SIGKILL` to every running child, and calls `_exit(code)`. It does not run
`finally` blocks, join Tasks or workers, or run module cleanup. The OS keeps
the low 8 bits of `code`. Codegen treats the call as not returning.
Program arguments are `std.env.args()` from SEP-039; this SEP does not
duplicate them.

### No shell

There is no `process.shell(command)`. A shell string mixes data and code:
any interpolated value can inject commands, and quoting rules differ between
`sh`, `bash`, and `cmd.exe`. A list of arguments has no such failure mode.
A program that wants a shell writes it explicitly:
`process.run('sh', ['-c', script])`, which makes the shell visible in the
source.

## Semantics: `std.shared`

### Creating and opening

`shared.create(name, size)` creates a new named buffer of `size` bytes,
filled with zeros, and maps it. It fails with `already_exists` if the name is
taken. `shared.open(name)` maps an existing buffer at its current size.
`shared.unlink(name)` removes the name; mappings already open stay valid until
released. Names are 1 to 30 characters from `[A-Za-z0-9_.-]`; the runtime
adds the leading `/` (macOS limits names to 31 bytes including it). Any other
name, and `size < 1`, is `Err(invalid_argument)`.

`shared.allocate(size)` maps an anonymous zero-filled buffer with no name. It
can be shared only with SEP-045 workers of the same process.

### Views

All offsets are byte offsets. An access of `n` bytes at `offset` requires
`0 <= offset` and `offset + n <= size(buffer)`; otherwise the program traps
with:

```text
shared buffer: offset 12 out of range for a 4-byte access in a 8-byte buffer
```

Byte order is the platform's (little-endian on every supported target).
Plain `get_*` / `set_*` may be unaligned. They have no ordering guarantee:
a concurrent plain write to the same bytes may be observed partially. The
runtime implements aligned plain accesses as relaxed atomics and unaligned
ones byte by byte, so a race is never undefined behavior in the runtime, only
a possibly torn value in the program.

### Atomics

`atomic_*` and `compare_exchange_*` are sequentially consistent. Their offset
must be aligned to the access size (4 or 8); a misaligned offset traps with
`shared buffer: offset 6 is not aligned for a 4-byte atomic`. `atomic_add`
wraps on overflow, like the C atomics it lowers to, and returns the previous
value. `compare_exchange` stores `desired` only when the current value equals
`expected`, and returns the value it found; the exchange succeeded when that
value equals `expected`.

Atomics on a shared mapping are lock-free on x86-64 and aarch64 for 4 and 8
bytes, so they work across processes. The runtime asserts
`__atomic_always_lock_free` for both sizes at build time.

`wait` / `notify` (futex style) are deferred. A blocking wait would stall the
SEP-040 event loop; an async wait needs a libuv worker thread per waiter,
which the default pool of four can exhaust. Processes coordinate with atomics
plus `io.sleep`, or through pipes; workers use SEP-045 channels.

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
program, as POSIX specifies.

A `SharedBuffer` reachable through a frozen value stays writable: freezing
applies to Sigil heap values, and the buffer's bytes are not one.

## Errors

`ProcessError` and `SharedError` are plain records with the SEP-018 shape.
Each reserves platform-independent codes; OS and libuv codes never appear in
`code`, only as context in `message`.

| Type | Codes |
|---|---|
| `ProcessError` | `invalid_argument`, `not_found`, `permission_denied`, `closed`, `backpressure`, `process_failure` |
| `SharedError` | `invalid_argument`, `not_found`, `already_exists`, `permission_denied`, `shared_failure` |

Other failures map to `process_failure` or `shared_failure`. Out-of-range and
misaligned `SharedBuffer` accesses are traps, not `Err`: they are programming
errors, and a `Result` on every `get_i64` would defeat the purpose of the
type. Allocation failure stays process-level (SEP-018).

`async main` may return `Result[None, ProcessError]` and
`Result[None, SharedError]`; `main` may return `Result[None, SharedError]`.
At that boundary an `Err` prints `process error [code]: message` or
`shared error [code]: message` to stderr and exits with status 1, as SEP-040
does for `IoError`. SEP-023's list of `main` return types gains these when
this SEP is implemented. Types are matched by `std` module identity, not by
record name.

This SEP adds no compile-time diagnostic codes. Invalid arguments are run-time
`Err` values (SEP-040 decision), and every type check is an ordinary E0300 /
E0307 signature mismatch.

## Runtime and ABI notes

- Location: `src/runtime/process/` (`process.c`, over libuv) and
  `src/runtime/shared/` (`shared.c`, POSIX only). Both are internal; nothing
  is exposed through SEP-038 FFI.
- Spawning uses `uv_spawn` on the SEP-040 loop without
  `UV_PROCESS_DETACHED`. The child record is a native Task backend object:
  user aliases plus internal holds, released in the `exit_cb` on the loop
  thread.
- Pipes are `uv_pipe_t` and reuse the `TcpStream` stream code path of
  SEP-040 (read queue, write admission, chunk queue, close). The shared code
  is written once over `uv_stream_t`.
- The runtime ignores `SIGPIPE` (`SIG_IGN`) once, when the libuv backend
  starts, so a write to a closed pipe returns `EPIPE` (`closed`) instead of
  killing the program. SEP-040 TCP needs the same. libuv resets signal
  dispositions in the child.
- `SharedBuffer` uses `shm_open(O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC, 0600)`,
  `ftruncate`, `mmap(MAP_SHARED)`, and closes the descriptor right after
  mapping. `open` reads the size with `fstat`. `allocate` uses
  `mmap(MAP_SHARED | MAP_ANONYMOUS)`.
- Views and atomics lower to direct calls of small C functions
  (`sigil_shared_get_i64`, ...) that do the bounds check and the access.
  They are leaf calls with no refcount traffic.
- Linking: using a native of `std.process` that waits links libuv, like those
  of `std.io` (SEP-056).
  Importing `std.shared` links no libuv; on Linux it adds `-lrt` (a stub on
  glibc 2.34 and later, required before). macOS needs no flag.
- Platforms: Linux in CI, macOS best effort, Windows deferred, as SEP-040
  decided. On Windows, `uv_spawn` would work but signals, `shm_open`, and the
  `ExitStatus.signal` field need their own design.

## Ownership and safety

- `spawn_child` copies `program`, `args`, `cwd`, and `env` into C strings
  before `uv_spawn`; no Sigil value is touched off the loop thread.
- Pipe writes snapshot their input at admission (SEP-040 decision 7): the
  caller's list is never read after the write is admitted.
- `ProcessResult.stdout` and `stderr` are built on the loop thread from
  native buffers.
- The child record outlives every user alias until `exit_cb`, so a callback
  never sees freed memory, and a reaped pid is never signalled.
- `SharedBuffer` handles have non-atomic refcounts like every Sigil value;
  only the native block's cross-runtime count is atomic.

## Performance

Targets hold on the Linux CI runner and are deliberately loose; they catch
order-of-magnitude regressions, not noise. Tests live in
`tests/performance/test_process_performance.py`, marked `e2e` and
`performance` with `E2E_SKIP`, and compile through `compile_program` from
`tests/e2e/native_harness.py`. Each measures wall time with
`time.perf_counter()` around `subprocess.run` of the compiled program,
subtracts the time of a baseline program (an empty `async main`), and uses a
30 s subprocess timeout. Shared memory names include the test's pid.

| Test | Workload | Assertion |
|---|---|---|
| spawn and wait | `await process.wait(child)` on `true`, 200 times in sequence | exit codes all 0; under 2.0 s |
| pipe throughput | write 64 MiB in 1 MiB chunks to `cat`, read it back with `count = 65536` in a second Task | byte count and a running sum match; time at most 4x a `head -c 64M /dev/zero \| cat > /dev/null` reference measured in the same test, plus 0.5 s |
| `run` capture | `process.run('head', ['-c', '16777216', '/dev/zero'])` | 16 MiB in `stdout`; under 1.0 s |
| cancel cleanup | cancel 50 `run` Tasks of `sleep 30` | program ends under 2.0 s; no child left (`/proc` scan for the test's children) |
| atomics across processes | parent creates a buffer, spawns 2 child programs that each do 1,000,000 `atomic_add_i64` on offset 0 | final value exactly 2,000,000; under 3.0 s |
| view throughput | 10,000,000 `set_i64` + `get_i64` in a loop | under 1.0 s |

The child programs of the atomics test are compiled from generated source
with the buffer name written in, so the test does not depend on
`std.env.args()`. Runtime stages are also covered earlier by C harness tests
under `tests/e2e/process/`, built like `tests/e2e/tasks/`.

## Implementation stages

Each stage is one pull request with its tests.

1. **Modules and native table.** Ship `src/std/process.sl` and
   `src/std/shared.sl` with their records, constants, and Sigil functions,
   the native table entries (with `private`), and the opaque types `Child`,
   `Pipe`, and `SharedBuffer`. Tests: imports, signatures, defaults,
   `--check` on usage examples, opaque-type rules (no `==`, no print, rejected
   in records).
2. **`std.shared`.** C runtime and lowering for create, open, unlink,
   allocate, views, bounds and alignment traps, atomics. Tests: native
   programs for every function and trap message; two-process atomic counter;
   the view-throughput performance test.
3. **Spawn and wait.** `spawn_child`, `wait`, `kill`, `pid`, `id`, exit
   status, argument validation, PATH resolution, kill-and-reap at `main`
   exit, `kill_on_drop`. Tests: C harness for the backend, native programs
   for every error code, the spawn-and-wait performance test, a zombie check.
4. **Pipes and `run`.** Generalize the SEP-040 stream code to `uv_stream_t`,
   add `Pipe` I/O, `run`, `SIGPIPE` handling. Tests: EOF, backpressure, close
   drain, cancel cleanup; the pipe-throughput, `run`, and cancel performance
   tests.
5. **`exit` and `main` boundaries.** `process.exit`, `ProcessError` and
   `SharedError` at `main`. Tests: output flushed before exit, children
   killed, exit status.
6. **Documentation.** `docs/lang/` page and runnable `docs/examples/`
   programs; set this SEP to `partial` (Windows deferred).

Stage 2 does not depend on SEP-023 codegen and can land first.

## Alternatives considered

- **`process.shell(command)`.** Rejected; see "No shell".
- **Methods on `Child` (`child.wait()`).** Rejected for consistency with
  `TcpStream`: compiler-owned handles expose module functions, and SEP-042
  native entries are module functions.
- **Kill on drop by default.** Rejected: dropping a `Child` while reading its
  pipe would kill it unexpectedly. Opt in with `kill_on_drop`; `run` does.
- **Wait for live children at `main` exit (Node).** Rejected: an external
  program can hang the exit with no trace in the source.
- **`IoError` for process failures.** Rejected: it has no `backpressure`
  code, and one error type per module keeps `try` simple.
- **Typed stdio modes (enum or union).** Rejected for now: enums are not
  implemented, and a union of three empty records costs more than a checked
  string.
- **`SharedBuffer` inside `std.process`.** Rejected: workers would import a
  module that links libuv just to share memory.
- **Sharing Sigil values in shared memory.** Rejected: heap pointers and
  refcounts are per process.

## Open questions

None. Deferred by decision: `wait`/`notify` on `SharedBuffer`, detached
children, process groups and terminals (PTY), Windows.

## See also

- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)
- [Async and Await](023-async-await.md)
- [Standard Library Modules](042-standard-library-modules.md)
- [Workers and Isolates](045-workers-and-isolates.md)
- [Result and Try](018-result-and-try.md)
- [SEP index](README.md#sep-index)
