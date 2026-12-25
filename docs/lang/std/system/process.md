# `std.system.process`: Child Processes

**Status: implemented.** Linux is tested, macOS is best effort, and Windows is
not supported yet.

`std.system.process` runs other programs from async code. Learn it in
[Child Processes](../../04-expert/10-processes.md).

```sigil
import std.formats.encoding as encoding
import std.system.process as process
from std.system.process import ProcessError

async fn main() -> Result[None, ProcessError]:
    let sorted = try await process.run('sort', input=encoding.utf8('b\na\n'))
    print(encoding.from_utf8_lossy(sorted.stdout).trim())
    print(process.success(sorted.status))
    match await process.run('no-such-program'):
        Ok(_) => print('started')
        Err(error) => print(error.reason)
    return Ok(None)
```

This prints `a`, `b`, `true`, and `NotFound`. Run
[`21d-child-processes.sl`](../../../examples/04-expert/21d-child-processes.sl) for a
complete program, and
[`21j-stopping-a-service.sl`](../../../examples/04-expert/21j-stopping-a-service.sl) for a
server that stops when it is asked.

## Run a program

```text
async fn run(program: string, args: list[string] = [], cwd: Option[string] = None,
    env: map[string, string] = {}, inherit_env: bool = true,
    input: Option[list[byte]] = None) -> Result[ProcessResult, ProcessError]
fn success(status: ExitStatus) -> bool
```

`run` starts the program, gives it `input` on its stdin, collects its output, and
waits for it. `success` is true for exit code 0.

| Record | Fields |
|---|---|
| `ProcessResult` | `status: ExitStatus`, `stdout: list[byte]`, `stderr: list[byte]` |
| `ExitStatus` | `code: Option[int32]` when the program exited, `signal: Option[int32]` when a signal ended it |

`env` adds variables to those of your program, or replaces them all with
`inherit_env=false`.

## Start a program

```text
async fn start(program: string, args: list[string] = [], cwd: Option[string] = None,
    env: map[string, string] = {}, inherit_env: bool = true, stdin: Stdio = Stdio.Inherit,
    stdout: Stdio = Stdio.Inherit, stderr: Stdio = Stdio.Inherit,
    kill_on_drop: bool = false) -> Result[Child, ProcessError]
async fn wait(child: Child) -> Result[ExitStatus, ProcessError]
fn kill(child: Child, signal: int32) -> Result[None, ProcessError]
fn pid(child: Child) -> int32
```

`Stdio` is an enum. `Inherit` shares the stream of your program, `Pipe` gives a
[pipe](#pipes) to it, and `Null` reads nothing and drops what is written. Every
`wait` returns the same status. The signals have names:

```text
const SIGHUP: int32
const SIGINT: int32
const SIGQUIT: int32
const SIGKILL: int32
const SIGTERM: int32
```

## Pipes

```text
fn stdin(child: Child) -> Option[Pipe]
fn stdout(child: Child) -> Option[Pipe]
fn stderr(child: Child) -> Option[Pipe]
async fn read(pipe: Pipe, count: int32) -> Result[Option[list[byte]], ProcessError]
async fn write(pipe: Pipe, data: list[byte]) -> Result[None, ProcessError]
async fn close(pipe: Pipe) -> Result[None, ProcessError]
```

The first three give `None` when that stream is not a pipe. `read`, `write`, and
`close` follow the rules of [`std.network.net`](../network/net.md#read). `Child` and `Pipe` are
opaque types, like [`TcpStream`](../network/net.md#tcpstream-and-tcplistener). `close` ends a
[`linear` or `affine`](../../04-expert/13-linear-and-affine.md) variable.

## This program

```text
fn id() -> int32
fn exit(code: int32) -> None
```

`id` is the process id. `exit` ends the program at once, from anywhere, and skips
`finally` blocks; see
[Exit status](../../04-expert/10-processes.md#exit-status-of-your-program).

## Stop this program

```text
async fn wait_for_stop() -> int32
fn finish_within(limit: Duration) -> None
```

`wait_for_stop` waits until somebody asks the program to stop, and gives `SIGTERM` or
`SIGINT`. From the call on, before the `await`, these two signals no longer end the
program. A second one does. Any number of Tasks and workers can wait, and after the
signal every call returns at once. A signal that the program was started to ignore, as
with `nohup`, stays ignored.

`finish_within` gives the program this long to end. At the limit:

- all Tasks and workers are cancelled, `finally` blocks run, and a line on stderr says how
  many there were;
- the status is 1, unless `main` returned another one that is not 0;
- one second later the program ends, whatever still runs.

A second call can only make the time shorter. In a worker the limit is that of its own
Tasks, and of the workers that it started; work without an `await` ends only with the
limit of the main thread. A C library cannot call either function.

See [Stop a service](../../04-expert/10-processes.md#stop-a-service).

## Errors

`ProcessError` is a record with `reason: ProcessReason` and `message: string`:

| Reason | Meaning |
|---|---|
| `InvalidArgument` | an empty name, a NUL character, a bad environment name, a signal outside 1 to 64, or a negative count |
| `NotFound` | no such program or folder |
| `PermissionDenied` | the system refused |
| `Closed` | the pipe was closed before |
| `Backpressure` | too many writes to the pipe still wait |
| `Other { errno: int32 }` | any other failure, with the number that the system gives it, or 0 |

A program that fails is not an error of `run`: look at its `status`.

[Standard library](../README.md)

Designed in: [SEP-044: Child Processes and Shared Buffers](../../../proposals/044-process.md), [SEP-069: Stopping a Service](../../../proposals/069-stopping-a-service.md).
