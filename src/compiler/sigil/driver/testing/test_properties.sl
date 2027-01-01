from property_cache import FailureFile, FileLock, SavedProperty, is_decimal, parse_failures, render_failures
import std.chrono.time as time
import std.files.path as path
import std.files.io as io
import std.formats.encoding as encoding
import std.system.process as process
from package_git_tree import package_sha256
from test_record import CaseRecord, blocks_retry
from property_process import MAX_CHOICES, PASSED, NO_VALUE, PropertyArgument, PropertyRun, interrupted, read_bytes, status_word
from property_process import shown_arguments, remove_temporary, execute, used_choices, failure_key
from property_shrink import ShrinkSearch, replay_property, shrink_property

extern 'C' fn sigilc_property_signals(enable: int32) -> int32
extern 'C' fn lseek(descriptor: int32, offset: int64, whence: int32) -> int64
extern 'C' fn getpid() -> int32
extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn close(descriptor: int32) -> int32

const SAVED_HEADER = 'sigil-property-v1'

export record PropertySettings:
    seed: string = ''
    count: int64 = 100
    max_shrinks: int64 = 1000
    replay_saved: bool = true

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

export record PropertyResult:
    process: Option[process.ProcessResult] = None
    observed: CaseRecord = CaseRecord {}
    error: string = ''
    report: PropertyReport

export fn property_failure_file(build_directory: string, source: string, name: string, lock: FileLock) -> FailureFile:
    let key = `{source.len()}:{source}{name}`
    let legacy = match package_sha256(key):
        Ok(digest) => path.join(build_directory, `.sigil-property-{digest}.failure`)
        Err(_) => ''
    let filename = path.join(build_directory, `{path.stem(source)}.test.failures.json`)
    return FailureFile(filename, legacy, name, lock)

export fn property_signals(enable: bool) -> int32:
    unsafe:
        return sigilc_property_signals(enable ? 1 : 0)

fn pid_text() -> string:
    unsafe:
        return getpid().to_string()

export fn property_seed(requested: string) -> string:
    if requested != '':
        return requested
    return time.now().since_epoch().nanoseconds().to_string()

fn property_complete(run: PropertyRun, status: Option[int64]) -> bool:
    let actual = run.status
    return actual is process.ProcessResult and process.success(actual.status) and (status ?? 0) == PASSED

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

async fn locked(lock: FileLock) -> None:
    loop lock.held:
        await time.sleep(time.milliseconds(5.0))
    lock.held := true

async fn write_failure(file: FailureFile, report: PropertyReport, choices: list[int64]) -> None:
    if choices.len() >= MAX_CHOICES:
        return
    await locked(file.lock)
    let entries = failure_entries(file)
    if entries is map[string, SavedProperty]:
        entries.set(file.name, SavedProperty { seed: report.seed, cases: report.cases, choices: choices })
        await update_entries(file, entries)
    file.lock.held := false

# Keeps a different counterexample written by another test runner.
async fn forget_failure(file: FailureFile, previous: SavedProperty) -> None:
    await locked(file.lock)
    let entries = failure_entries(file)
    if entries is map[string, SavedProperty]:
        let latest = read_failure(file, entries)
        if latest is SavedProperty and latest.seed == previous.seed and latest.cases == previous.cases and latest.choices == previous.choices:
            let _ = entries.remove(file.name)
            await update_entries(file, entries)
    file.lock.held := false

async fn saved_property(program: string, index: string, owner: string, settings: PropertySettings,
                        filename: FailureFile, extra: map[string, string]) -> Option[PropertyResult]:
    let saved = failure_entries(filename)
    if saved is not map[string, SavedProperty]:
        return None
    let previous = read_failure(filename, saved)
    if previous is not SavedProperty:
        return None
    let search = ShrinkSearch(program, index, owner, previous.choices, settings.max_shrinks, '', extra)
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
    await forget_failure(filename, previous)
    return None

async fn solved_property(program: string, index: string, owner: string, settings: PropertySettings,
                         filename: FailureFile, candidates: list[list[int64]], extra: map[string, string]) -> Option[PropertyResult]:
    for arguments in candidates:
        if interrupted():
            return None
        let search = ShrinkSearch(program, index, owner, [], settings.max_shrinks, '', extra)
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
                             failures: FailureFile, candidates: list[list[int64]] = [],
                             extra: map[string, string] = {}) -> PropertyResult:
    let folder = path.parent(program)
    let slot = extra.get('SIGIL_TEST_SLOT', index.to_string())
    let status_file = path.join(folder, `property-status.{slot}`)
    let shown_file = path.join(folder, `property-values.{slot}`)
    let index_text = index.to_string()
    let owner = pid_text()
    if settings.replay_saved:
        let saved = await saved_property(program, index_text, owner, settings, failures, extra)
        if saved is PropertyResult:
            return saved
    if candidates.len() != 0:
        let solved = await solved_property(program, index_text, owner, settings, failures, candidates, extra)
        if solved is PropertyResult:
            return solved
    let args = [index_text, 'run', owner, '', status_file, settings.seed, '0', settings.count.to_string()]
    let initial = await execute(program, args, 60, capture, status_file, extra)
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
    let rerun = await execute(program, rerun_args, 10, true, extra=extra)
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
        let search = ShrinkSearch(program, index_text, owner, choices, settings.max_shrinks, failure, extra)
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
