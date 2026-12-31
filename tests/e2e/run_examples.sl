# Run from the repository root. Both runners use example_expectations.json.
import std.chrono.time as time
import std.files.io as io
import std.files.path as path
import std.formats.encoding as encoding
import std.formats.json as json
from std.formats.json import FromJson
import std.system.env as env
import std.system.process as process

@derive(FromJson)
record Example:
    path: string
    exit_code: int32
    stdout: Option[string]

@derive(FromJson)
record Diagnostic:
    stage: string
    severity: string
    code: Option[string]
    message: string
    file: string
    line: Option[int64]
    column: Option[int64]
    endLine: Option[int64]
    endColumn: Option[int64]

@derive(FromJson)
record RejectedExample:
    path: string
    diagnostics: list[Diagnostic]

@derive(FromJson)
record DiagnosticOutput:
    schema: string
    diagnostics: list[Diagnostic]

record AuditError:
    message: string

fn report_failure(example: string, message: string) -> bool:
    print(`FAIL {example}: {message}`)
    return false

async fn invoke(program: string, arguments: list[string], seconds: int64) -> Result[process.ProcessResult, Error]:
    let pending = process.run(program, arguments, input=[])
    let ended = try await time.timeout(pending, time.seconds(seconds))
    return Ok(try ended)

async fn run_example(compiler: string, example: Example, build_dir: string, optimize: bool) -> Result[process.ProcessResult, Error]:
    let args = ['build', `--build-dir={build_dir}`]
    if optimize:
        args.append('--optimize')
    args.append(path.join('docs/examples', example.path))
    let built = try await invoke(compiler, args, 600)
    if not process.success(built.status):
        return Err(AuditError { message: `build failed\n{encoding.from_utf8_lossy(built.stderr)}{encoding.from_utf8_lossy(built.stdout)}` })
    return await invoke(path.join(build_dir, path.stem(example.path)), [], 30)

async fn check_example(compiler: string, example: Example, output: string) -> Result[None, Error]:
    let build_dir = path.join(output, example.path)
    let result = try await run_example(compiler, example, build_dir, false)
    let status = result.status.code ?? -1
    if status != example.exit_code:
        return Err(AuditError { message: `expected exit {example.exit_code}, got {status}\n{encoding.from_utf8_lossy(result.stderr)}` })
    let expected = example.stdout
    if expected is string and result.stdout != encoding.utf8(expected):
        return Err(AuditError { message: `unexpected stdout\n{encoding.from_utf8_lossy(result.stdout)}` })
    let optimized = match await run_example(compiler, example, build_dir, true):
        Err(error) => Err(AuditError { message: `optimized {error.message}` })
        Ok(run) => Ok(run)
    let fast = try optimized
    if fast.status.code != result.status.code or fast.stdout != result.stdout or fast.stderr != result.stderr:
        return Err(AuditError { message: 'optimized run differs in exit code, stdout or stderr' })
    return Ok(None)

async fn check_rejection(compiler: string, example: RejectedExample) -> Result[None, Error]:
    let run = try await invoke(compiler, ['check', '--format=json', path.join('docs/examples', example.path)], 30)
    if not process.success(run.status):
        return Err(AuditError { message: `check failed\n{encoding.from_utf8_lossy(run.stderr)}` })
    let raw = encoding.from_utf8_lossy(run.stdout)
    let report = try json.parse_as[DiagnosticOutput](raw)
    if report.schema != 'sigilc.diagnostics/1' or report.diagnostics != example.diagnostics:
        return Err(AuditError { message: `unexpected diagnostics\n{raw}` })
    return Ok(None)

async fn main() -> Result[None, Error]:
    let args = env.args()
    if args.len() not in [2, 3]:
        return Err(AuditError { message: 'usage: run_examples COMPILER BUILD_DIR [PATH_SUBSTRING]' })
    let raw = try await io.read_text('tests/e2e/example_expectations.json')
    let examples = try json.parse_as[list[Example]](raw)
    let rejected_raw = try await io.read_text('tests/e2e/example_diagnostics.json')
    let rejections = try json.parse_as[list[RejectedExample]](rejected_raw)
    let compiler = args.get(0)
    let output = try path.absolute(args.get(1))
    let filter = args.get(2, '')
    let passed: int64 = 0
    let failed: int64 = 0
    for example in examples:
        if not example.path.contains(filter):
            continue
        let successful = match await check_example(compiler, example, output):
            Ok(_) => true
            Err(error) => report_failure(example.path, error.message)
        if successful:
            passed += 1
        else:
            failed += 1
    print(`{passed} passed, {failed} failed`)
    let rejected: int64 = 0
    let wrong: int64 = 0
    for example in rejections:
        if not example.path.contains(filter):
            continue
        let successful = match await check_rejection(compiler, example):
            Ok(_) => true
            Err(error) => report_failure(example.path, error.message)
        if successful:
            rejected += 1
        else:
            wrong += 1
    print(`{rejected} diagnostic cases passed, {wrong} failed`)
    if passed + failed + rejected + wrong == 0:
        return Err(AuditError { message: `No examples match '{filter}'` })
    if failed + wrong != 0:
        return Err(AuditError { message: 'Example audit failed' })
    return Ok(None)
