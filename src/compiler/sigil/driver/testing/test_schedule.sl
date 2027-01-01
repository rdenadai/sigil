# Runs the compiled test cases, up to `jobs` at a time, and reports them in the order
# of their files and declarations.
from test_case import ScheduledCase, Trial
from table_expansion import row_seed
from compiler_diagnostics import write_report
from test_properties import PropertyReport, PropertySettings, property_signals
from property_process import interrupted
from test_report import TestOutcome, case_passed, ended_abruptly, report_case, run_case, run_property_case

extern 'C' fn sysconf(name: int32) -> int64

const ONLINE_CPUS: int32 = 84

export class ScheduledFile:
    pub written: string
    pub cases: list[ScheduledCase]

    fn new(written: string, cases: list[ScheduledCase]):
        self.written = written
        self.cases = cases

export record ScheduleSettings:
    json: bool
    fail_fast: bool
    capture: bool
    properties: PropertySettings
    jobs: int64 = 1
    profile: string = ''

export class ScheduleResult:
    pub passed: int64 = 0
    pub failures: int64 = 0
    # Every case in JSON, and the failed ones otherwise.
    pub results: list[TestOutcome] = []
    # The signal that stopped the properties, or 0.
    pub interrupted: int32 = 0
    # Why a process may not have recorded all that it ran, or empty.
    pub lost: string = ''

fn file_header(file: ScheduledFile, seed: string) -> string:
    let seeds = false
    for item in file.cases:
        seeds := seeds or item.parameterized
    let count = file.cases.len()
    let noun = count == 1 ? 'test' : 'tests'
    let shown = seeds ? ` with seed {seed}` : ''
    return `running {count} {noun} from {file.written}{shown}\n`

fn with_inputs(outcome: TestOutcome, inputs: string, place: string = '') -> TestOutcome:
    let lines = [outcome.message]
    if place != '':
        lines.append(`explicit case: {place}`)
    if inputs != '':
        lines.append(`inputs: {inputs}`)
    return TestOutcome { ...outcome, message: '\n'.join(lines) }

fn merged(base: map[string, string], more: map[string, string]) -> map[string, string]:
    let both: map[string, string] = {}
    for key, value in base:
        both.set(key, value)
    for key, value in more:
        both.set(key, value)
    return both

# The explicit cases of a row, then its test. The first failure ends the result.
async fn run_one(item: ScheduledCase, settings: ScheduleSettings) -> TestOutcome:
    let failed = item.failed
    if failed is TestOutcome:
        return failed
    for trial in item.trials:
        let outcome = await run_case(item.program, item.filename, item.name, item.explicit, settings.capture,
                                     merged(item.environment, trial.environment))
        if not case_passed(outcome):
            return with_inputs(outcome, trial.inputs, trial.place)
    if not item.parameterized:
        let outcome = await run_case(item.program, item.filename, item.name, item.index, settings.capture,
                                     item.environment)
        return case_passed(outcome) ? outcome : with_inputs(outcome, item.inputs)
    let seed = settings.properties.seed
    let properties = item.stream ? PropertySettings { ...settings.properties, seed: row_seed(seed, item.name) } : settings.properties
    let outcome = await run_property_case(item.program, item.filename, item.name, item.index, settings.capture,
                                          properties, item.failures, item.candidates, item.environment)
    let report = outcome.property
    let shown = report is PropertyReport and item.stream ? TestOutcome { ...outcome, property: PropertyReport { ...report, seed: seed } } : outcome
    return case_passed(shown) ? shown : with_inputs(shown, item.inputs)

fn record_outcome(totals: ScheduleResult, item: ScheduledCase, outcome: TestOutcome, settings: ScheduleSettings) -> None:
    let succeeded = case_passed(outcome)
    if totals.lost == '' and ended_abruptly(outcome):
        totals.lost := `'{outcome.name}' did not end on its own`
    if succeeded:
        totals.passed += 1
    else:
        totals.failures += 1
    if settings.json or not succeeded:
        let budget = settings.properties.count
        totals.results.append(TestOutcome { ...outcome, source: item.written, profile: settings.profile, budget: budget })
    if not settings.json:
        report_case(outcome)

# A header of a file, or one of its cases.
class Entry:
    pub item: Option[ScheduledCase]
    pub header: string

    fn new(item: Option[ScheduledCase], header: string):
        self.item = item
        self.header = header

class Queue:
    pub entries: list[Entry]
    pub settings: ScheduleSettings
    pub totals: ScheduleResult
    # The next entry to start, and the next one to report.
    pub next: int64 = 0
    pub head: int64 = 0
    pub stopped: bool = false
    pub properties: int64 = 0
    pub done: map[int64, TestOutcome] = {}

    fn new(entries: list[Entry], settings: ScheduleSettings, totals: ScheduleResult):
        self.entries = entries
        self.settings = settings
        self.totals = totals

# The position of the next case to start, if one may still start.
fn claim(queue: Queue) -> Option[int64]:
    loop queue.next < queue.entries.len():
        if queue.stopped or queue.totals.interrupted != 0 or (queue.properties > 0 and interrupted()):
            return None
        let position = queue.next
        queue.next += 1
        if queue.entries.get(position).item is ScheduledCase:
            return position
    return None

# Reports in the order of the declarations: a case waits for those before it.
fn flush(queue: Queue) -> None:
    loop queue.head < queue.entries.len():
        let position = queue.head
        let entry = queue.entries.get(position)
        let item = entry.item
        if item is ScheduledCase:
            let outcome = queue.done.get(position)
            if outcome is not TestOutcome:
                return
            record_outcome(queue.totals, item, outcome, queue.settings)
        else:
            # A header waits for its first case to start; a file without cases has none.
            let empty = position + 1 >= queue.entries.len() or queue.entries.get(position + 1).item is None
            if not empty and position + 1 >= queue.next:
                return
            if not queue.settings.json and (not queue.settings.fail_fast or queue.totals.failures == 0):
                write_report(1, entry.header)
        queue.head += 1

async fn run_case_at(queue: Queue, position: int64, item: ScheduledCase) -> None:
    if item.parameterized:
        if queue.properties == 0:
            let _ = property_signals(true)
        queue.properties += 1
    let outcome = await run_one(item, queue.settings)
    let stopped_by_signal = item.parameterized and interrupted()
    if item.parameterized:
        queue.properties -= 1
        if queue.properties == 0:
            let signal = property_signals(false)
            if signal != 0:
                queue.totals.interrupted := signal
    if stopped_by_signal:
        return
    if queue.settings.fail_fast and not case_passed(outcome):
        queue.stopped := true
    queue.done.set(position, outcome)

async fn work(queue: Queue) -> None:
    loop true:
        let position = claim(queue)
        if position is not int64:
            return
        flush(queue)
        let item = queue.entries.get(position).item
        if item is ScheduledCase:
            await run_case_at(queue, position, item)
        flush(queue)

export async fn run_schedule(files: list[ScheduledFile], settings: ScheduleSettings) -> ScheduleResult:
    let entries: list[Entry] = []
    let cases: int64 = 0
    for file in files:
        entries.append(Entry(None, file_header(file, settings.properties.seed)))
        for item in file.cases:
            entries.append(Entry(item, ''))
            cases += 1
    let queue = Queue(entries, settings, ScheduleResult())
    let workers: list[Task[None]] = []
    for number in 0..max(int64(1), min(settings.jobs, cases)):
        workers.append(spawn(work(queue)))
    for worker in workers:
        await worker
    flush(queue)
    return queue.totals

# `--jobs 0` asks for one job for each CPU.
export fn job_count(requested: int64) -> int64:
    if requested != 0:
        return requested
    unsafe:
        return max(int64(1), sysconf(ONLINE_CPUS))
