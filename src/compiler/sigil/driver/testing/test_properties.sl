from property_cache import FailureFile, SavedProperty, is_decimal, parse_failures, render_failures
import std.chrono.time as time
import std.files.path as path
import std.files.io as io
import std.formats.encoding as encoding
import std.system.process as process
import std.system.env as env
from std.system.process import ProcessError, ProcessResult
from package_git_tree import package_sha256, sha256_bytes
from build_workspace import temporary_directory
from test_record import CaseRecord, blocks_retry, record_environment, take_record

extern 'C' fn sigilc_property_signals(enable: int32) -> int32
extern 'C' fn sigilc_property_signal() -> int32
extern 'C' fn lseek(descriptor: int32, offset: int64, whence: int32) -> int64
extern 'C' fn getpid() -> int32
extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], count: int64) -> int64
extern 'C' fn close(descriptor: int32) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn rmdir(directory: string) -> int32
extern 'C' fn unlink(filename: string) -> int32

const OUTPUT_LIMIT: int64 = 65536
const MAX_CHOICES: int64 = 65536
const SHRINK_NEIGHBORS: int64 = 8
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
    too_large: bool = false
    reproduced: bool = false
    saved: bool = false
    solved: bool = false
    shrinks: int64 = 0
    counterexample: list[PropertyArgument] = []
    # A provider of the test failed, or nothing confirms that its scopes were
    # released, so the case is not run again.
    held: bool = false

record PropertyRun:
    status: Option[process.ProcessResult] = None
    timeout: bool = false
    error: string = ''
    observed: CaseRecord = CaseRecord {}

export record PropertyResult:
    process: Option[process.ProcessResult] = None
    observed: CaseRecord = CaseRecord {}
    error: string = ''
    report: PropertyReport

class ShrinkSearch:
    # Count attempts on distinct candidates. Storing the vectors themselves
    # can cost hundreds of MiB for large generated cases.
    pub seen: set[string] = {}
    pub best: list[int64]
    pub remaining: int64
    pub shrinks: int64 = 0
    pub started: time.Instant = time.monotonic()
    pub program: string
    pub index: string
    pub owner: string
    pub status_file: string = ''
    pub shown_file: string = ''
    pub failure: string
    # An attempt that must not be repeated ends the search.
    pub blocked: bool = false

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

record PropertyReplay:
    execution: PropertyRun
    used: list[int64] = []
    shown: list[PropertyArgument] = []
    failed: bool = false

export fn property_failure_file(build_directory: string, source: string, name: string) -> FailureFile:
    let key = `{source.len()}:{source}{name}`
    let legacy = match package_sha256(key):
        Ok(digest) => path.join(build_directory, `.sigil-property-{digest}.failure`)
        Err(_) => ''
    let filename = path.join(build_directory, `{path.stem(source)}.test.failures.json`)
    return FailureFile { path: filename, legacy: legacy, name: name }

export fn property_signals(enable: bool) -> int32:
    unsafe:
        return sigilc_property_signals(enable ? 1 : 0)

fn interrupted() -> bool:
    unsafe:
        return sigilc_property_signal() != 0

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

async fn inherited_process(program: string, args: list[string], filename: string, watch: CaseWatch, limit: int64) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, env=record_environment(program, args.get(0)),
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

async fn captured_process(program: string, args: list[string], filename: string, watch: CaseWatch, limit: int64) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, env=record_environment(program, args.get(0)),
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

async fn executed(program: string, args: list[string], seconds: int64, capture: bool, filename: string = '') -> PropertyRun:
    if interrupted():
        return PropertyRun {}
    let watch = CaseWatch()
    let limit = duration_ms('SIGIL_PROPERTY_CASE_MS', 10000)
    let maximum = seconds == 60 ? int64(60000) : seconds == 1 ? duration_ms('SIGIL_PROPERTY_ATTEMPT_MS', 1000) : limit
    let task = capture ? captured_process(program, args, filename, watch, limit) : inherited_process(program, args, filename, watch, limit)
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

async fn execute(program: string, args: list[string], seconds: int64, capture: bool, filename: string = '') -> PropertyRun:
    let run = await executed(program, args, seconds, capture, filename)
    return PropertyRun { ...run, observed: await take_record(program, args.get(0)) }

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

fn legacy_failure(filename: string) -> Option[SavedProperty]:
    if filename == '':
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

# Do not replace a symlink or truncate the saved cases of other properties
# when the cache is larger than the reader can safely consume.
# A worker would initialize the compiler globals again and create a
# second test plan. Use the same no-follow descriptor check as read_bytes.
fn cache_size(filename: string) -> int64:
    unsafe:
        let descriptor = sigilc_open_regular(filename, 0)
        if descriptor < 0:
            return descriptor == -1 ? int64(0) : int64(-1)
        let size = lseek(descriptor, 0, 2)
        let _ = close(descriptor)
        return size

fn failure_entries(file: FailureFile) -> Option[map[string, SavedProperty]]:
    let size = cache_size(file.path)
    if size < 0 or size > 8388608:
        return None
    let bytes = read_bytes(file.path, size + 1)
    if bytes.len() != size:
        return None
    return parse_failures(encoding.from_utf8_lossy(bytes))

fn read_failure(file: FailureFile, entries: map[string, SavedProperty]) -> Option[SavedProperty]:
    let entry = entries.get(file.name)
    if entry is SavedProperty:
        return entry
    return legacy_failure(file.legacy)

async fn update_entries(file: FailureFile, entries: map[string, SavedProperty]) -> None:
    if interrupted():
        return
    if entries.len() == 0:
        remove_temporary(file.path)
    else:
        let written = await io.write_text(file.path, render_failures(entries), atomic=true)
        let success = match written:
            Ok(_) => true
            Err(_) => false
        if not success:
            return
    if file.legacy != '':
        remove_temporary(file.legacy)

async fn write_failure(file: FailureFile, report: PropertyReport, choices: list[int64]) -> None:
    if choices.len() >= MAX_CHOICES:
        return
    let entries = failure_entries(file)
    if entries is not map[string, SavedProperty]:
        return
    entries.set(file.name, SavedProperty { seed: report.seed, cases: report.cases, choices: choices })
    await update_entries(file, entries)

fn failure_key(run: PropertyRun) -> string:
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
    return not interrupted() and search.remaining > 0 and search.started.elapsed().seconds() < 60.0

fn clear_replay(folder: string, filename: string) -> None:
    remove_temporary(filename)
    unsafe:
        let _ = rmdir(folder)

async fn replay_property(search: ShrinkSearch, choices: list[int64], show: bool, mode: string = 'replay') -> PropertyReplay:
    if interrupted() or search.blocked:
        return PropertyReplay { execution: PropertyRun {} }
    # One private directory per attempt prevents overwriting a file left
    # by an earlier child. Only the saved failure needs a durable write.
    let folder = match temporary_directory(path.parent(search.program)):
        Ok(directory) => directory
        Err(_) => ''
    if folder == '':
        return PropertyReplay { execution: PropertyRun {} }
    let input_file = path.join(folder, 'choices')
    let ready = match await io.write_bytes(input_file, encode_choices(choices)):
        Ok(_) => true
        Err(_) => false
    if not ready:
        clear_replay(folder, input_file)
        return PropertyReplay { execution: PropertyRun {} }
    let shown_file = show ? search.shown_file : ''
    let args = [search.index, mode, search.owner, shown_file, search.status_file, input_file]
    let execution = await execute(search.program, args, show ? 10 : 1, true)
    let words = read_bytes(search.status_file, (MAX_CHOICES + 1) * 8)
    let position = status_word(words, 0) ?? NO_VALUE
    let values = show ? shown_arguments(search.shown_file) : []
    let result_key = failure_key(execution)
    search.blocked := blocks_retry(execution.observed)
    remove_temporary(search.status_file)
    remove_temporary(search.shown_file)
    clear_replay(folder, input_file)
    return PropertyReplay {
        execution: execution, used: used_choices(words), shown: values,
        failed: not search.blocked and position >= 0 and result_key != '' and (search.failure == '' or result_key == search.failure),
    }

async fn try_smaller(search: ShrinkSearch, choices: list[int64]) -> bool:
    if not can_try(search) or not simpler(choices, search.best):
        return false
    let fingerprint = match sha256_bytes(encode_choices(choices)):
        Ok(digest) => digest
        Err(_) => ''
    if fingerprint != '' and not search.seen.add(fingerprint):
        return false
    search.remaining -= 1
    let replay = await replay_property(search, choices, false)
    if replay.failed and simpler(replay.used, search.best):
        search.best := replay.used
        search.shrinks += 1
        return true
    return false

async fn replace_choices(search: ShrinkSearch, indices: list[int64], value: int64) -> bool:
    let candidate = search.best.clone()
    for index in indices:
        if index >= candidate.len():
            return false
        candidate.set(index, value)
    return await try_smaller(search, candidate)

fn previous_word(word: int64) -> int64:
    return word == int64.lowest() ? int64.highest() : word - 1

async fn lower_choices(search: ShrinkSearch, indices: list[int64]) -> None:
    let index = indices.get(0)
    let original = search.best.get(index)
    if original == 0:
        return
    for small in [int64(0), int64(1), int64(2)]:
        if await replace_choices(search, indices, small):
            return
    # The top bit of an unsigned choice does not belong to its sign. Keep
    # arithmetic on its upper 63 bits in range and preserve its low bit.
    let parity = original & 1
    let low: int64 = 0
    let high = (original >> 1) & int64.highest()
    loop high - low > 1 and can_try(search):
        let middle = low + ((high - low) // 2)
        if await replace_choices(search, indices, (middle << 1) | parity):
            high := middle
        else:
            low := middle
    let last = (high << 1) | parity
    if last != 0:
        let _ = await replace_choices(search, indices, previous_word(last))

fn without_block(choices: list[int64], start: int64, size: int64) -> list[int64]:
    let remaining: list[int64] = []
    for index in 0..choices.len():
        if index < start or index >= start + size:
            remaining.append(choices.get(index))
    return remaining

async fn remove_blocks(search: ShrinkSearch) -> None:
    let size = search.best.len() // 2
    loop size > 0 and can_try(search):
        let start = search.best.len() - size
        loop start >= 0 and can_try(search):
            let candidate = without_block(search.best, start, size)
            if not await try_smaller(search, candidate):
                if start > 0 and candidate.get(start - 1) != 0:
                    candidate.set(start - 1, previous_word(candidate.get(start - 1)))
                    let _ = await try_smaller(search, candidate)
                start -= size <= SHRINK_NEIGHBORS ? 1 : size // 2
            start := min(start, search.best.len() - size)
        size := size <= SHRINK_NEIGHBORS ? size - 1 : size // 2

async fn clear_blocks(search: ShrinkSearch) -> None:
    for size in [SHRINK_NEIGHBORS, int64(4), int64(2)]:
        let start = search.best.len() - size
        loop start >= 0 and can_try(search):
            let indices: list[int64] = []
            for index in start..(start + size):
                indices.append(index)
            let _ = await replace_choices(search, indices, 0)
            start -= size

async fn lower_equal_choices(search: ShrinkSearch) -> None:
    let counts: map[int64, int64] = {}
    for choice in search.best:
        if choice != 0:
            counts.set(choice, counts.get(choice, 0) + 1)
    let repeated: list[int64] = []
    for choice, count in counts:
        if count > 1:
            repeated.append(choice ^ int64.lowest())
    repeated.sort()
    let next = repeated.len()
    loop next > 0 and can_try(search):
        next -= 1
        let value = repeated.get(next) ^ int64.lowest()
        let indices: list[int64] = []
        for index in 0..search.best.len():
            if search.best.get(index) == value:
                indices.append(index)
        if indices.len() > 1:
            await lower_choices(search, indices)

async fn exchange_choices(search: ShrinkSearch) -> None:
    let first: int64 = 0
    loop first < search.best.len() and can_try(search):
        let second = first + 1
        loop second < search.best.len() and second <= first + SHRINK_NEIGHBORS and can_try(search):
            let left = search.best.get(first)
            let right = search.best.get(second)
            if unsigned_less(right, left):
                let candidate = search.best.clone()
                candidate.set(first, right)
                candidate.set(second, left)
                let _ = await try_smaller(search, candidate)
            second += 1
        first += 1

async fn move_between_choices(search: ShrinkSearch) -> None:
    let first: int64 = 0
    loop first < search.best.len() and can_try(search):
        let second = first + 1
        loop second < search.best.len() and second <= first + SHRINK_NEIGHBORS and can_try(search):
            let step = search.best.get(first)
            loop step > 0 and second < search.best.len() and can_try(search):
                let left = search.best.get(first)
                let right = search.best.get(second)
                if step <= left and right > 0 and step <= int64.highest() - right:
                    let candidate = search.best.clone()
                    candidate.set(first, left - step)
                    candidate.set(second, right + step)
                    if await try_smaller(search, candidate):
                        continue
                step := step // 2
            second += 1
        first += 1

async fn remove_elements(search: ShrinkSearch) -> None:
    let index: int64 = 0
    loop index < search.best.len() and can_try(search):
        for size in int64(1)..int64(5):
            let start = index + 1 + size
            loop index < search.best.len() and start + size <= search.best.len() and can_try(search):
                let count = search.best.get(index)
                if count <= 0:
                    break
                let remaining = without_block(search.best, start, size)
                remaining.set(index, count - 1)
                if not await try_smaller(search, remaining):
                    start += size
        index += 1

async fn shrink_property(search: ShrinkSearch) -> PropertyReplay:
    let original = search.best
    let previous: int64 = -1
    loop can_try(search) and previous != search.shrinks:
        previous := search.shrinks
        await remove_blocks(search)
        await clear_blocks(search)
        let count = search.best.len()
        loop count > 0 and can_try(search):
            count -= 1
            if count < search.best.len():
                await lower_choices(search, [count])
        await lower_equal_choices(search)
        await exchange_choices(search)
        await move_between_choices(search)
        if previous == search.shrinks:
            await remove_elements(search)
    let reduced = await replay_property(search, search.best, true)
    if reduced.failed or interrupted():
        return reduced
    # The reduced case stopped reproducing the failure. Only persist an
    # original case that still fails the same way when replayed on its own.
    search.shrinks := 0
    search.best := original
    return await replay_property(search, original, true)

async fn saved_property(program: string, index: string, owner: string, settings: PropertySettings,
                        filename: FailureFile) -> Option[PropertyResult]:
    let saved = failure_entries(filename)
    if saved is not map[string, SavedProperty]:
        return None
    let previous = read_failure(filename, saved)
    if previous is not SavedProperty:
        return None
    let search = ShrinkSearch(program, index, owner, previous.choices, settings.max_shrinks, '')
    let initial = await replay_property(search, previous.choices, true)
    if initial.failed:
        search.best := initial.used
        search.failure := failure_key(initial.execution)
        let reduced = await shrink_property(search)
        if reduced.failed:
            let report = PropertyReport { seed: previous.seed, cases: previous.cases, counterexample: reduced.shown,
                                          shrinks: search.shrinks, reproduced: true, saved: true }
            await write_failure(filename, report, search.best)
            return PropertyResult { process: reduced.execution.status, error: reduced.execution.error, report: report, observed: reduced.execution.observed }
    # Keep a different counterexample written by another test runner.
    let entries = failure_entries(filename)
    if entries is not map[string, SavedProperty]:
        return None
    let latest = read_failure(filename, entries)
    if latest is SavedProperty and latest.seed == previous.seed and latest.cases == previous.cases and latest.choices == previous.choices:
        let _ = entries.remove(filename.name)
        await update_entries(filename, entries)
    return None

async fn solved_property(program: string, index: string, owner: string, settings: PropertySettings,
                         filename: FailureFile, candidates: list[list[int64]]) -> Option[PropertyResult]:
    for arguments in candidates:
        if interrupted():
            return None
        let search = ShrinkSearch(program, index, owner, [], settings.max_shrinks, '')
        let initial = await replay_property(search, arguments, true, mode='try')
        if not initial.failed or initial.used.len() == 0 or initial.used.len() >= MAX_CHOICES:
            continue
        search.best := initial.used
        search.failure := failure_key(initial.execution)
        let reduced = await shrink_property(search)
        if reduced.failed:
            let report = PropertyReport { seed: settings.seed, cases: 1, counterexample: reduced.shown,
                                          shrinks: search.shrinks, reproduced: true, solved: true }
            await write_failure(filename, report, search.best)
            return PropertyResult { process: reduced.execution.status, error: reduced.execution.error, report: report, observed: reduced.execution.observed }
    return None

export async fn run_property(program: string, index: int64, settings: PropertySettings, capture: bool,
                             failures: FailureFile, candidates: list[list[int64]] = []) -> PropertyResult:
    let folder = path.parent(program)
    let status_file = path.join(folder, 'property-status')
    let shown_file = path.join(folder, 'property-values')
    let index_text = index.to_string()
    let owner = pid_text()
    if settings.replay_saved:
        let saved = await saved_property(program, index_text, owner, settings, failures)
        if saved is PropertyResult:
            return saved
    if candidates.len() != 0:
        let solved = await solved_property(program, index_text, owner, settings, failures, candidates)
        if solved is PropertyResult:
            return solved
    let args = [index_text, 'run', owner, '', status_file, settings.seed, '0', settings.count.to_string()]
    let initial = await execute(program, args, 60, capture, status_file)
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
    if interrupted() or not failed or rejected_value:
        return PropertyResult { process: initial.status, error: initial.error, report: report, observed: initial.observed }
    if blocks_retry(initial.observed):
        let held = PropertyReport { ...report, held: true }
        return PropertyResult { process: initial.status, error: initial.error, report: held, observed: initial.observed }
    let rerun_args = [index_text, 'run', owner, shown_file, status_file, settings.seed, last.to_string(), '1']
    let rerun = await execute(program, rerun_args, 10, true)
    let replay_words = read_bytes(status_file, (MAX_CHOICES + 1) * 8)
    let replay = status_word(replay_words, 0)
    let values = shown_arguments(shown_file)
    remove_temporary(status_file)
    remove_temporary(shown_file)
    if interrupted() or property_complete(rerun, replay):
        let final_report = PropertyReport { ...report, flaky: not initial.timeout }
        return PropertyResult { process: initial.status, error: initial.error, report: final_report }
    let choices = used_choices(replay_words)
    let failure = failure_key(rerun)
    if blocks_retry(rerun.observed):
        let held = PropertyReport { ...report, held: true, counterexample: values }
        return PropertyResult { process: rerun.status, error: rerun.error, report: held, observed: rerun.observed }
    if choices.len() >= MAX_CHOICES:
        let large = PropertyReport { ...report, too_large: true, counterexample: values }
        return PropertyResult { process: rerun.status, error: rerun.error, report: large }
    if replay is int64 and replay >= 0 and failure != '':
        let search = ShrinkSearch(program, index_text, owner, choices, settings.max_shrinks, failure)
        let simplified = await shrink_property(search)
        if search.blocked:
            let held = PropertyReport { ...report, held: true, counterexample: values }
            return PropertyResult { process: rerun.status, error: rerun.error, report: held, observed: rerun.observed }
        if simplified.failed:
            let found = PropertyReport { ...report, counterexample: simplified.shown, shrinks: search.shrinks, reproduced: true }
            await write_failure(failures, found, search.best)
            return PropertyResult { process: simplified.execution.status, error: simplified.execution.error, report: found, observed: simplified.execution.observed }
        let unstable = PropertyReport { ...report, flaky: not interrupted() }
        return PropertyResult { process: rerun.status, error: rerun.error, report: unstable }
    let final_report = PropertyReport { ...report, counterexample: values }
    return PropertyResult { process: rerun.status, error: rerun.error, report: final_report, observed: rerun.observed }
