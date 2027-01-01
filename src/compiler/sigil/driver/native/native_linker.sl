import std.chrono.time as time
import std.formats.encoding as encoding
import std.system.process as process

extern 'C' fn dprintf(descriptor: int32, format: string, ...) -> int32

# Keep the per-tool budget in sync with the stage-zero driver's BUILD_TIMEOUT.
const BUILD_TIMEOUT: int64 = 600

export fn command_timeout(program: string, args: list[string], seconds: int64) -> int32:
    let command = ' '.join([program, ...args])
    unsafe:
        let _ = dprintf(2, 'Error: command %s timed out after %ss\n', command, string(seconds))
    return 124

fn linker_result(program: string, args: list[string], result: process.ProcessResult) -> int32:
    let status = result.status.code ?? (128 + (result.status.signal ?? 0))
    unsafe:
        if status != 0:
            let _ = dprintf(2, 'Error executing command: %s %s\n', program, ' '.join(args))
        if result.stdout.len() != 0:
            let out = encoding.from_utf8_lossy(result.stdout)
            if status == 0:
                let _ = dprintf(1, '%s', out)
            else:
                let _ = dprintf(2, '--- stdout ---\n%s\n', out)
        if result.stderr.len() != 0:
            let err = encoding.from_utf8_lossy(result.stderr)
            if status == 0:
                let _ = dprintf(2, '%s', err)
            else:
                let _ = dprintf(2, '--- stderr ---\n%s\n', err)
    return status

fn launch_error(program: string, issue: process.ProcessError) -> int32:
    unsafe:
        if issue.reason == process.ProcessReason.NotFound:
            let _ = dprintf(2, 'Command not found: %s\n', program)
        else:
            let _ = dprintf(2, 'Error: %s: %s\n', program, issue.message)
    return 1

export async fn invoke_linker(program: string, args: list[string], seconds: int64 = BUILD_TIMEOUT) -> int32:
    let result = await time.timeout(process.run(program, args), time.seconds(float64(seconds)))
    return match result:
        Ok(Ok(output)) => linker_result(program, args, output)
        Ok(Err(problem)) => launch_error(program, problem)
        Err(_) => command_timeout(program, args, seconds)
