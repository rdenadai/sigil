# How the property runner starts a test program, one case or attempt at a time.
from property_cache import is_decimal
import std.chrono.time as time
import std.formats.encoding as encoding
import std.system.process as process
import std.system.env as env
from std.system.process import ProcessError, ProcessResult
from test_record import CaseRecord, record_environment, take_record

extern 'C' fn sigilc_property_signal() -> int32
extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], count: int64) -> int64
extern 'C' fn close(descriptor: int32) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn unlink(filename: string) -> int32

const OUTPUT_LIMIT: int64 = 65536

export const MAX_CHOICES: int64 = 65536

export const PASSED: int64 = -1

export const NO_VALUE: int64 = -2

export record PropertyArgument:
    name: string
    text: string

export record PropertyRun:
    status: Option[process.ProcessResult] = None
    timeout: bool = false
    error: string = ''
    observed: CaseRecord = CaseRecord {}

export fn interrupted() -> bool:
    unsafe:
        return sigilc_property_signal() != 0

export fn read_bytes(filename: string, limit: int64) -> list[byte]:
    let bytes: list[byte] = []
    unsafe:
        let descriptor = sigilc_open_regular(filename, 1)
        if descriptor < 0:
            return bytes
        let buffer = calloc(limit, 1)
        if not buffer.is_null():
            let used: int64 = 0
            loop used < limit:
                let length = read(descriptor, buffer.offset(used), limit - used)
                if length <= 0:
                    break
                used += length
            for index in 0..used:
                bytes.append(buffer.offset(index).read())
            free(buffer)
        let _ = close(descriptor)
    return bytes

export fn status_word(bytes: list[byte], offset: int64) -> Option[int64]:
    if bytes.len() < offset + 8:
        return None
    let word: int64 = 0
    for position in 0..8:
        word := word | (int64(bytes.get(offset + int64(position))) << (int64(position) * 8))
    return word

export fn shown_arguments(filename: string) -> list[PropertyArgument]:
    let parts = encoding.from_utf8_lossy(read_bytes(filename, OUTPUT_LIMIT)).split('\0')
    let arguments: list[PropertyArgument] = []
    let index: int64 = 0
    loop index + 2 < parts.len():
        arguments.append(PropertyArgument { name: parts.get(index), text: parts.get(index + 1) })
        index += 2
    return arguments

export fn remove_temporary(filename: string) -> None:
    unsafe:
        let _ = unlink(filename)

# A property may run many cases in one child. Reset the case clock
# whenever the status word changes, leaving startup to the suite timeout.
class CaseWatch:
    pub expired: bool = false

fn duration_ms(name: string, fallback: int64) -> int64:
    let configured = env.get(name) ?? ''
    if is_decimal(configured, fallback.to_string()) and int64(configured) > 0:
        return int64(configured)
    return fallback

async fn watch_case(child: process.Child, filename: string, watch: CaseWatch, limit: int64) -> None:
    let last: Option[int64] = None
    let since = time.monotonic()
    loop true:
        await time.sleep(time.milliseconds(250.0))
        if interrupted():
            let _ = process.kill(child, process.SIGKILL)
            return
        if filename == '':
            continue
        let current = status_word(read_bytes(filename, 8), 0)
        if current is None or current != last:
            last := current
            since := time.monotonic()
        else if since.elapsed().seconds() * 1000.0 > float64(limit):
            let stopped = process.kill(child, process.SIGKILL)
            watch.expired := match stopped:
                Ok(_) => true
                Err(_) => false
            return

fn case_environment(program: string, index: string, extra: map[string, string]) -> map[string, string]:
    let environment = record_environment(program, extra.get('SIGIL_TEST_SLOT', index))
    for key, value in extra:
        environment.set(key, value)
    return environment

async fn inherited_process(program: string, args: list[string], filename: string, watch: CaseWatch, limit: int64,
                           extra: map[string, string]) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, env=case_environment(program, args.get(0), extra),
                                        stdin=process.Stdio.Null, kill_on_drop=true)
    let monitor = spawn(watch_case(child, filename, watch, limit))
    let ended = await process.wait(child)
    cancel(monitor)
    let status = try ended
    return Ok(ProcessResult { status: status, stdout: [], stderr: [] })

async fn read_output(pipe: process.Pipe) -> Result[list[byte], process.ProcessError]:
    let ring: list[byte] = []
    let next: int64 = 0
    loop true:
        let chunk = try await process.read(pipe, 16384)
        if chunk is not list[byte]:
            break
        for value in chunk:
            if ring.len() < OUTPUT_LIMIT:
                ring.append(value)
            else:
                ring.set(next, value)
                next := (next + 1) % OUTPUT_LIMIT
    if next == 0:
        return Ok(ring)
    let ordered: list[byte] = []
    for index in 0..ring.len():
        ordered.append(ring.get((next + index) % ring.len()))
    return Ok(ordered)

async fn captured_process(program: string, args: list[string], filename: string, watch: CaseWatch, limit: int64,
                          extra: map[string, string]) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, env=case_environment(program, args.get(0), extra),
                                        stdin=process.Stdio.Null, stdout=process.Stdio.Pipe,
                                        stderr=process.Stdio.Pipe, kill_on_drop=true)
    let output = process.stdout(child)
    let errors = process.stderr(child)
    if output is not process.Pipe or errors is not process.Pipe:
        return Err(ProcessError { reason: process.ProcessReason.Closed, message: 'Could not capture a test stream' })
    let stderr = spawn(read_output(errors))
    let stdout = spawn(read_output(output))
    let monitor = spawn(watch_case(child, filename, watch, limit))
    let ended = await process.wait(child)
    cancel(monitor)
    let status = try ended
    return Ok(ProcessResult { status: status, stdout: try await stdout, stderr: try await stderr })

async fn executed(program: string, args: list[string], seconds: int64, capture: bool, filename: string,
                  extra: map[string, string]) -> PropertyRun:
    if interrupted():
        return PropertyRun {}
    let watch = CaseWatch()
    # A `timeout` of the project replaces the limit of each case; shorter limits stay.
    let configured = extra.get('SIGIL_TEST_TIMEOUT', '')
    let limit = configured == '' ? duration_ms('SIGIL_PROPERTY_CASE_MS', 10000) : int64(configured)
    let attempt = duration_ms('SIGIL_PROPERTY_ATTEMPT_MS', 1000)
    let maximum = seconds == 60 ? int64(60000) : seconds == 1 ? (configured == '' ? attempt : min(attempt, limit)) : limit
    let task = capture ? captured_process(program, args, filename, watch, limit, extra) : inherited_process(program, args, filename, watch, limit, extra)
    let result = await time.timeout(task, time.milliseconds(float64(maximum)))
    let timed_out = match result:
        Ok(_) => false
        Err(_) => true
    if watch.expired or (seconds != 60 and timed_out):
        let count = limit % 1000 == 0 ? `{limit // 1000}s` : `{limit}ms`
        return PropertyRun { timeout: true, error: `timed out: the case takes more than {count}` }
    return match result:
        Ok(inner) => process_result(inner)
        Err(_) => PropertyRun { timeout: true, error: `timed out after {seconds}s` }

export async fn execute(program: string, args: list[string], seconds: int64, capture: bool, filename: string = '',
                        extra: map[string, string] = {}) -> PropertyRun:
    let run = await executed(program, args, seconds, capture, filename, extra)
    return PropertyRun { ...run, observed: await take_record(program, extra.get('SIGIL_TEST_SLOT', args.get(0))) }

fn process_result(result: Result[process.ProcessResult, process.ProcessError]) -> PropertyRun:
    return match result:
        Ok(finished) => PropertyRun { status: finished }
        Err(problem) => PropertyRun { error: problem.message }

export fn used_choices(bytes: list[byte], offset: int64 = 8) -> list[int64]:
    let choices: list[int64] = []
    loop offset + 8 <= bytes.len():
        choices.append(status_word(bytes, offset) ?? 0)
        offset += 8
    return choices

export fn encode_choices(choices: list[int64]) -> list[byte]:
    let bytes: list[byte] = []
    for number in choices:
        for position in 0..8:
            bytes.append(byte((number >> (int64(position) * 8)) & 255))
    return bytes

export fn failure_key(run: PropertyRun) -> string:
    if run.timeout:
        return 'timeout'
    let finished = run.status
    if finished is not process.ProcessResult:
        return ''
    let status = finished.status.code ?? -(finished.status.signal ?? 1)
    let lines = encoding.from_utf8_lossy(finished.stderr).lines()
    let reason = ''
    let place = ''
    for line in lines:
        if line.starts_with('assertion failed:') or line.starts_with('contract violated:'):
            reason := line
        else if line.starts_with('  --> '):
            place := line
        else if reason == '' and line != '':
            reason := line
    return ''.join([status.to_string(), ':', reason, ':', place])
