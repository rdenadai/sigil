# Child Processes

**Status: implemented.** `std.system.process` works on Linux; macOS is best effort and
Windows is future work. See [SEP-044](../../proposals/044-process.md). For
memory that two processes share, see [Shared memory](11-shared-memory.md).

`std.system.process` starts other programs from async code, reads what they write,
and waits for them:

```sigil
import std.formats.encoding as encoding
import std.system.process as process
from std.system.process import ProcessError

async fn main() -> Result[None, ProcessError]:
    let listed = try await process.run('ls', ['-l'])
    print(encoding.from_utf8_lossy(listed.stdout))
    print(process.success(listed.status))
    return Ok(None)
```

Run [`21d-child-processes.sl`](../../examples/04-expert/21d-child-processes.sl)
for a complete program.

There is no shell. The program and its arguments are separate values, so no
argument is ever read as a command. To use a shell, name it:
`process.run('sh', ['-c', script])`.

A program name without `/` is searched in the absolute folders of `PATH`;
empty and relative entries are skipped, so a name never runs a file from
the current directory. A path such as `./tool` is relative to `cwd` when it
is set. `run` keeps all of the output in memory; read a large output from
the pipes of `start` instead.

## Run a program

`process.run(program, args=[], cwd=None, env={}, inherit_env=true, input=None)`
starts the program, reads its output, waits for it, and returns a
`ProcessResult` with `status`, `stdout`, and `stderr`. The output is bytes;
[`encoding.from_utf8_lossy`](../std/formats/encoding.md#text-and-bytes) turns it into text.

A program that exits with a code other than 0 is still `Ok`. Look at the
status:

| `ExitStatus` field | Set when |
|---|---|
| `code: Option[int32]` | the program exited, with this code |
| `signal: Option[int32]` | a signal ended it |

`process.success(status)` is true for code 0. `Err` means that the program
could not start: `NotFound`, `PermissionDenied`, or `InvalidArgument` for
an empty name, a NUL character, or a bad environment name.

`input` gives the program bytes to read on its stdin. Without it, stdin is
empty.

## Start a program and talk to it

`process.start` returns a `Child` once the program runs. Each of its standard
streams is `Stdio.Inherit` (shared with your program, the default),
`Stdio.Pipe`, or `Stdio.Null`, which reads nothing and drops what is written.

```sigil
from std.system.process import Pipe, Stdio

let child = try await process.start('cat', stdin=Stdio.Pipe, stdout=Stdio.Pipe)
let input = process.stdin(child)
if input is Pipe:
    try await process.write(input, encoding.utf8('ping'))
    try await process.close(input)
let output = process.stdout(child)
if output is Pipe:
    let reply = try await process.read(output, 100)
    print(encoding.from_utf8_lossy(reply ?? []))
let status = try await process.wait(child)
```

`process.stdin`, `process.stdout`, and `process.stderr` return the `Pipe`, or
`None` when that stream is not a pipe. `read`, `write`, and `close` work like
those of `std.network.net`: `read` returns `None` at the end, and `close` waits for
the bytes already written.

| Call | Use |
|---|---|
| `process.wait(child)` | the `ExitStatus`; every later call returns it again |
| `process.kill(child, signal)` | send `process.SIGTERM`, `process.SIGKILL`, or another number |
| `process.pid(child)` | the system's id of the child |
| `process.id()` | the id of your own program |

## When children end

- A child that nobody waits for is still reaped: it never becomes a zombie.
- When `async main` ends, the children that still run are killed.
- `process.start(..., kill_on_drop=true)` kills the child as soon as your
  program no longer refers to it. A Task of `wait` does, until it ends. `run`
  always asks for this, so cancelling a `run` Task stops its program.
- When your program no longer refers to a `Child`, its pipes close.

## Exit status of your program

Return the status from `main` (`fn main() -> int32`) when cleanup matters:
`finally` blocks run and Tasks finish first. `process.exit(code)` ends the
program at once, from anywhere. It writes out what `print` and open files
hold, kills the running children, and skips `finally` blocks and pending
Tasks.

## Stop a service

`systemd`, Docker, and Ctrl+C ask a program to stop with a signal, which ends it at
once. A program that wants to finish its work first waits for that signal:

```sigil
async fn main() -> Result[None, Error]:
    let server = try await net.listen('0.0.0.0', 8080)
    let _ = spawn(serve(server))

    let _ = await process.wait_for_stop()            # SIGTERM or Ctrl+C
    net.stop(server)                             # no new clients
    process.finish_within(time.seconds(30))      # the present ones have 30 seconds
    return Ok(None)
```

`main` waits for the Tasks that it spawned, and for its workers, so the clients that
are there get their answers. `finish_within` limits that wait. At the limit, what is
left is cancelled, its `finally` blocks run, and the program ends with status 1. One
second later it ends in any case.

- A second signal ends the program at once: press Ctrl+C twice.
- Call `wait_for_stop` early. Before the first call, a signal ends the program.
- A loop that never ends holds the program until the limit. Cancel its Task when the
  service stops.
- Ctrl+C in a terminal reaches the child processes as well, and ends those that do not
  wait for it.
- Every worker can call both. One signal wakes them all, so each stops its own listener.

Run [`21j-stopping-a-service.sl`](../../examples/04-expert/21j-stopping-a-service.sl)
for a complete program.

## Is it a terminal?

`io.stdout().is_terminal()` from `std.files.io` is true when the output goes to a
terminal, and false for files and pipes. Use it to decide whether to print
colors or progress bars.

[Previous: C functions](09-c-ffi.md) | [Expert](README.md) | Next: [Shared memory](11-shared-memory.md)

Designed in: [SEP-044: Child Processes and Shared Buffers](../../proposals/044-process.md), [SEP-069: Stopping a Service](../../proposals/069-stopping-a-service.md).
