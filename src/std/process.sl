module std.process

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

# Where a standard stream of a child goes: to that of this program, to a pipe, or nowhere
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

fn mode_of(stream: Stdio) -> int32:
    return match stream:
        Stdio.Inherit => 0
        Stdio.Pipe => 1
        Stdio.Null => 2

# The natives take flat values: C has no layout for an Option argument or a map.
fn launch(program: string, args: list[string], cwd: Option[string], env: map[string, string], inherit_env: bool, stdin: Stdio, stdout: Stdio, stderr: Stdio, kill_on_drop: bool) -> Task[Result[Child, ProcessError]]:
    let names: list[string] = []
    let values: list[string] = []
    for name in env.keys():
        names.append(name)
        values.append(env.get(name, ''))
    let has_cwd = cwd is None ? 0 : 1
    return start_child(program, args, cwd ?? '', has_cwd, names, values, inherit_env ? 1 : 0, mode_of(stdin), mode_of(stdout), mode_of(stderr), kill_on_drop ? 1 : 0)

export fn start(program: string, args: list[string] = [], cwd: Option[string] = None, env: map[string, string] = {}, inherit_env: bool = true, stdin: Stdio = Stdio.Inherit, stdout: Stdio = Stdio.Inherit, stderr: Stdio = Stdio.Inherit, kill_on_drop: bool = false) -> Task[Result[Child, ProcessError]]:
    return launch(program, args, cwd, env, inherit_env, stdin, stdout, stderr, kill_on_drop)

fn pipe_of(child: Child, index: int32) -> Option[Pipe]:
    let found = child_pipe(child, index)
    return match found:
        Ok(pipe) => pipe
        _ => None

export fn stdin(child: Child) -> Option[Pipe]:
    return pipe_of(child, 0)

export fn stdout(child: Child) -> Option[Pipe]:
    return pipe_of(child, 1)

export fn stderr(child: Child) -> Option[Pipe]:
    return pipe_of(child, 2)

# A child may exit without reading all of its input; that is not a failure of `run`.
async fn feed(child: Child, data: list[byte]) -> Result[None, ProcessError]:
    let pipe = try child_pipe(child, 0)
    let _ = await write(pipe, data)
    let _ = await close(pipe)
    return Ok(None)

export async fn run(program: string, args: list[string] = [], cwd: Option[string] = None, env: map[string, string] = {}, inherit_env: bool = true, input: Option[list[byte]] = None) -> Result[ProcessResult, ProcessError]:
    let child = try await launch(program, args, cwd, env, inherit_env, input is None ? Stdio.Null : Stdio.Pipe, Stdio.Pipe, Stdio.Pipe, true)
    # Both streams are read at once, so a child that fills one pipe cannot wait forever on the other.
    let output = spawn(read_all(try child_pipe(child, 1)))
    let errors = spawn(read_all(try child_pipe(child, 2)))
    if input is not None:
        let _ = await feed(child, input ?? [])
    let status = try await wait(child)
    return Ok(ProcessResult { status: status, stdout: try await output, stderr: try await errors })

export fn success(status: ExitStatus) -> bool:
    return (status.code ?? -1) == 0
