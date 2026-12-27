import std.chrono.time as time
import std.files.fs as fs
import std.files.path as path
import std.files.io as io
import std.formats.encoding as encoding
import std.system.process as process
from package_git_tree import package_sha256

extern 'C' fn getpid() -> int32
extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], count: int64) -> int64
extern 'C' fn close(descriptor: int32) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn unlink(filename: string) -> int32

const OUTPUT_LIMIT: int64 = 65536
const MAX_CHOICES: int64 = 65536
const PASSED: int64 = -1
const NO_VALUE: int64 = -2
const SAVED_HEADER = 'sigil-property-v1'

export record PropertySettings:
    seed: string = ''
    count: int64 = 100
    max_shrinks: int64 = 1000
    replay_saved: bool = true

export record PropertyArgument:
    name: string
    text: string

export record PropertyReport:
    seed: string
    cases: int64
    complete: bool = false
    value_failed: bool = false
    flaky: bool = false
    saved: bool = false
    shrinks: int64 = 0
    counterexample: list[PropertyArgument] = []

record PropertyRun:
    status: Option[process.ProcessResult] = None
    timeout: bool = false
    error: string = ''

export record PropertyResult:
    process: Option[process.ProcessResult] = None
    error: string = ''
    report: PropertyReport

class ShrinkSearch:
    pub best: list[int64]
    pub remaining: int64
    pub shrinks: int64 = 0
    pub started: time.Instant = time.monotonic()
    pub program: string
    pub index: string
    pub owner: string
    pub status_file: string = ''
    pub shown_file: string = ''
    pub input_file: string = ''
    pub failure: string

    fn new(program: string, index: string, owner: string, best: list[int64], remaining: int64, failure: string):
        self.program = program
        self.index = index
        self.owner = owner
        self.best = best
        self.remaining = remaining
        self.failure = failure
        let folder = path.parent(program)
        self.status_file := path.join(folder, 'property-status')
        self.shown_file := path.join(folder, 'property-values')
        self.input_file := path.join(folder, 'property-choices')

record PropertyReplay:
    execution: PropertyRun
    used: list[int64] = []
    shown: list[PropertyArgument] = []
    failed: bool = false

record SavedProperty:
    seed: string
    cases: int64
    choices: list[int64]

export fn property_failure_file(build_directory: string, source: string, name: string) -> string:
    let key = `{source.len()}:{source}{name}`
    return match package_sha256(key):
        Ok(digest) => path.join(path.join(build_directory, '.property-failures'), digest)
        Err(_) => ''

fn pid_text() -> string:
    unsafe:
        return getpid().to_string()

export fn property_seed(requested: string) -> string:
    if requested != '':
        return requested
    return time.now().since_epoch().nanoseconds().to_string()

fn read_bytes(filename: string, limit: int64) -> list[byte]:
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

fn status_word(bytes: list[byte], offset: int64) -> Option[int64]:
    if bytes.len() < offset + 8:
        return None
    let word: int64 = 0
    for position in 0..8:
        word := word | (int64(bytes.get(offset + int64(position))) << (int64(position) * 8))
    return word

fn shown_arguments(filename: string) -> list[PropertyArgument]:
    let parts = encoding.from_utf8_lossy(read_bytes(filename, OUTPUT_LIMIT)).split('\0')
    let arguments: list[PropertyArgument] = []
    let index: int64 = 0
    loop index + 2 < parts.len():
        arguments.append(PropertyArgument { name: parts.get(index), text: parts.get(index + 1) })
        index += 2
    return arguments

fn remove_temporary(filename: string) -> None:
    unsafe:
        let _ = unlink(filename)

async fn inherited_process(program: string, args: list[string]) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, stdin=process.Stdio.Null, kill_on_drop=true)
    let status = try await process.wait(child)
    return Ok(process.ProcessResult { status: status, stdout: [], stderr: [] })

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

async fn captured_process(program: string, args: list[string]) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, stdin=process.Stdio.Null, stdout=process.Stdio.Pipe,
                                        stderr=process.Stdio.Pipe, kill_on_drop=true)
    let output = process.stdout(child)
    let errors = process.stderr(child)
    if output is not process.Pipe or errors is not process.Pipe:
        return Err(process.ProcessError { reason: process.ProcessReason.Closed, message: 'Could not capture a test stream' })
    let stderr = spawn(read_output(errors))
    let stdout = spawn(read_output(output))
    let status = try await process.wait(child)
    return Ok(process.ProcessResult { status: status, stdout: try await stdout, stderr: try await stderr })

async fn execute(program: string, args: list[string], seconds: int64, capture: bool) -> PropertyRun:
    let task = capture ? captured_process(program, args) : inherited_process(program, args)
    let result = await time.timeout(task, time.seconds(float64(seconds)))
    return match result:
        Ok(inner) => process_result(inner)
        Err(_) => PropertyRun { timeout: true, error: `timed out after {seconds}s` }

fn process_result(result: Result[process.ProcessResult, process.ProcessError]) -> PropertyRun:
    return match result:
        Ok(finished) => PropertyRun { status: finished }
        Err(problem) => PropertyRun { error: problem.message }

fn property_complete(run: PropertyRun, status: Option[int64]) -> bool:
    let actual = run.status
    return actual is process.ProcessResult and process.success(actual.status) and (status ?? 0) == PASSED

fn used_choices(bytes: list[byte], offset: int64 = 8) -> list[int64]:
    let choices: list[int64] = []
    loop offset + 8 <= bytes.len():
        choices.append(status_word(bytes, offset) ?? 0)
        offset += 8
    return choices

fn encode_choices(choices: list[int64]) -> list[byte]:
    let bytes: list[byte] = []
    for number in choices:
        for position in 0..8:
            bytes.append(byte((number >> (int64(position) * 8)) & 255))
    return bytes

fn is_decimal(text: string, maximum: string) -> bool:
    if text == '' or text.len() > maximum.len() or text.len() == maximum.len() and text > maximum:
        return false
    for digit in text:
        if digit < c'0' or digit > c'9':
            return false
    return true

fn read_failure(filename: string) -> Option[SavedProperty]:
    if filename == '':
        return None
    let directory = match fs.info(path.parent(filename), follow=false):
        Ok(details) => details.kind == 'directory'
        Err(_) => false
    if not directory:
        return None
    let bytes = read_bytes(filename, MAX_CHOICES * 8 + 64)
    let head: list[byte] = []
    let breaks: int64 = 0
    for index in 0..min(bytes.len(), 64):
        let byte_value = bytes.get(index)
        head.append(byte_value)
        if byte_value == b'\n':
            breaks += 1
            if breaks == 3:
                break
    if breaks != 3 or (bytes.len() - head.len()) % 8 != 0 or bytes.len() - head.len() >= MAX_CHOICES * 8:
        return None
    let lines = encoding.from_utf8_lossy(head).split('\n')
    if lines.get(0) != SAVED_HEADER:
        return None
    let seed = lines.get(1)
    let cases = lines.get(2)
    if not is_decimal(seed, '18446744073709551615') or not is_decimal(cases, '9223372036854775807') or int64(cases) == 0:
        return None
    return SavedProperty { seed: seed, cases: int64(cases), choices: used_choices(bytes, head.len()) }

async fn write_failure(filename: string, report: PropertyReport, choices: list[int64]) -> None:
    if filename == '' or choices.len() >= MAX_CHOICES:
        return
    let directory = path.parent(filename)
    let ready = match fs.make_dir(directory, parents=true):
        Ok(_) => match fs.info(directory, follow=false):
            Ok(details) => details.kind == 'directory'
            Err(_) => false
        Err(_) => false
    if not ready:
        return
    let bytes = encoding.utf8(`{SAVED_HEADER}\n{report.seed}\n{report.cases}\n`)
    for part in encode_choices(choices):
        bytes.append(part)
    let _ = await io.write_bytes(filename, bytes, atomic=true)

fn failure_key(run: PropertyRun) -> string:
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

fn unsigned_less(left: int64, right: int64) -> bool:
    let bias = int64.lowest()
    return (left ^ bias) < (right ^ bias)

fn simpler(left: list[int64], right: list[int64]) -> bool:
    if left.len() != right.len():
        return left.len() < right.len()
    for index in 0..left.len():
        let a = left.get(index)
        let b = right.get(index)
        if a != b:
            return unsigned_less(a, b)
    return false

fn can_try(search: ShrinkSearch) -> bool:
    return search.remaining > 0 and search.started.elapsed().seconds() < 60.0

async fn replay_property(search: ShrinkSearch, choices: list[int64], show: bool) -> PropertyReplay:
    let written = await io.write_bytes(search.input_file, encode_choices(choices), atomic=true)
    let ready = match written:
        Ok(_) => true
        Err(_) => false
    if not ready:
        return PropertyReplay { execution: PropertyRun {} }
    let shown_file = show ? search.shown_file : ''
    let args = [search.index, 'replay', search.owner, shown_file, search.status_file, search.input_file]
    let execution = await execute(search.program, args, show ? 10 : 1, true)
    let words = read_bytes(search.status_file, (MAX_CHOICES + 1) * 8)
    let position = status_word(words, 0) ?? NO_VALUE
    let values = show ? shown_arguments(search.shown_file) : []
    let result_key = failure_key(execution)
    remove_temporary(search.status_file)
    remove_temporary(search.shown_file)
    remove_temporary(search.input_file)
    return PropertyReplay {
        execution: execution, used: used_choices(words), shown: values,
        failed: position >= 0 and result_key != '' and (search.failure == '' or result_key == search.failure),
    }

async fn try_smaller(search: ShrinkSearch, choices: list[int64]) -> bool:
    if not can_try(search) or not simpler(choices, search.best):
        return false
    search.remaining -= 1
    let replay = await replay_property(search, choices, false)
    if replay.failed and simpler(replay.used, search.best):
        search.best := replay.used
        search.shrinks += 1
        return true
    return false

async fn replace_choice(search: ShrinkSearch, index: int64, value: int64) -> bool:
    if index >= search.best.len() or not unsigned_less(value, search.best.get(index)):
        return false
    let candidate = search.best.clone()
    candidate.set(index, value)
    return await try_smaller(search, candidate)

async fn lower_choice(search: ShrinkSearch, index: int64) -> None:
    let original = search.best.get(index)
    if original == 0:
        return
    for small in [int64(0), int64(1), int64(2)]:
        if await replace_choice(search, index, small):
            return
    if original < 0:
        let _ = await replace_choice(search, index, original >> 1)
        if index >= search.best.len() or search.best.get(index) < 0:
            return
    let high = search.best.get(index)
    let low = high & 1
    loop high - low > 2 and can_try(search):
        let middle = low + ((high - low) // 4) * 2
        if middle == low:
            break
        if await replace_choice(search, index, middle):
            high := middle
        else:
            low := middle
    if high > 0:
        let _ = await replace_choice(search, index, high - 1)

async fn remove_blocks(search: ShrinkSearch) -> None:
    let size = search.best.len() // 2
    loop size > 0 and can_try(search):
        let start = search.best.len() - size
        loop start >= 0 and can_try(search):
            let candidate: list[int64] = []
            for index in 0..search.best.len():
                if index < start or index >= start + size:
                    candidate.append(search.best.get(index))
            if await try_smaller(search, candidate):
                let last = search.best.len() - size
                start := start < last ? start : last
            else:
                start -= 1
        size := size // 2

async fn shrink_property(search: ShrinkSearch) -> PropertyReplay:
    let previous: int64 = -1
    loop can_try(search) and previous != search.shrinks:
        previous := search.shrinks
        await remove_blocks(search)
        let count = search.best.len()
        loop count > 0 and can_try(search):
            count -= 1
            if count < search.best.len():
                await lower_choice(search, count)
    return await replay_property(search, search.best, true)

async fn saved_property(program: string, index: string, owner: string, settings: PropertySettings,
                        filename: string) -> Option[PropertyResult]:
    let previous = read_failure(filename)
    if previous is not SavedProperty:
        return None
    let search = ShrinkSearch(program, index, owner, previous.choices, settings.max_shrinks, '')
    let initial = await replay_property(search, previous.choices, true)
    if initial.failed:
        search.failure := failure_key(initial.execution)
        let reduced = await shrink_property(search)
        if reduced.failed:
            let report = PropertyReport { seed: previous.seed, cases: previous.cases, counterexample: reduced.shown,
                                          shrinks: search.shrinks, saved: true }
            await write_failure(filename, report, search.best)
            return PropertyResult { process: reduced.execution.status, error: reduced.execution.error, report: report }
    # Keep a different counterexample written by another test runner.
    let latest = read_failure(filename)
    if latest is SavedProperty and latest.seed == previous.seed and latest.cases == previous.cases and latest.choices == previous.choices:
        remove_temporary(filename)
    return None

export async fn run_property(program: string, index: int64, settings: PropertySettings, capture: bool,
                             failures: string = '') -> PropertyResult:
    let folder = path.parent(program)
    let status_file = path.join(folder, 'property-status')
    let shown_file = path.join(folder, 'property-values')
    let index_text = index.to_string()
    let owner = pid_text()
    if settings.replay_saved and failures != '':
        let saved = await saved_property(program, index_text, owner, settings, failures)
        if saved is PropertyResult:
            return saved
    let args = [index_text, 'run', owner, '', status_file, settings.seed, '0', settings.count.to_string()]
    let initial = await execute(program, args, 60, capture)
    let words = read_bytes(status_file, 16)
    let state = status_word(words, 0)
    remove_temporary(status_file)
    if property_complete(initial, state):
        let report = PropertyReport { seed: settings.seed, cases: settings.count, complete: true }
        return PropertyResult { process: initial.status, report: report }
    let rejected_value = (state ?? 0) == NO_VALUE
    let last = (rejected_value ? status_word(words, 8) : state) ?? -1
    let failed = last >= 0 and last < settings.count
    let report = PropertyReport { seed: settings.seed, cases: failed ? last + 1 : 0, value_failed: rejected_value }
    if not failed or rejected_value:
        return PropertyResult { process: initial.status, error: initial.error, report: report }
    let rerun_args = [index_text, 'run', owner, shown_file, status_file, settings.seed, last.to_string(), '1']
    let rerun = await execute(program, rerun_args, 10, true)
    let replay_words = read_bytes(status_file, (MAX_CHOICES + 1) * 8)
    let replay = status_word(replay_words, 0)
    let values = shown_arguments(shown_file)
    remove_temporary(status_file)
    remove_temporary(shown_file)
    if property_complete(rerun, replay):
        let final_report = PropertyReport { ...report, flaky: not initial.timeout }
        return PropertyResult { process: initial.status, error: initial.error, report: final_report }
    let choices = used_choices(replay_words)
    let failure = failure_key(rerun)
    if settings.max_shrinks > 0 and choices.len() > 0 and choices.len() < MAX_CHOICES and failure != '':
        let search = ShrinkSearch(program, index_text, owner, choices, settings.max_shrinks, failure)
        let simplified = await shrink_property(search)
        if simplified.failed:
            let found = PropertyReport { ...report, counterexample: simplified.shown, shrinks: search.shrinks }
            await write_failure(failures, found, search.best)
            return PropertyResult { process: simplified.execution.status, error: simplified.execution.error, report: found }
    let final_report = PropertyReport { ...report, counterexample: values }
    if replay is int64 and replay >= 0 and failure != '':
        await write_failure(failures, final_report, choices)
    return PropertyResult { process: rerun.status, error: rerun.error, report: final_report }
