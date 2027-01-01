from property_cache import FailureFile
from test_record import CaseRecord, TestFailure, record_environment, take_record
import std.chrono.time as time
import std.formats.encoding as encoding
import std.system.process as process
from std.system.process import ProcessError, ProcessResult
from compiler_diagnostics import Diagnostic, diagnostic_list, json_block, json_string, write_report
from test_properties import PropertyReport, PropertySettings, run_property

const TIMEOUT: int32 = 60

# The limit of one invocation in milliseconds, when the project sets `timeout`.
fn invocation_limit(extra: map[string, string]) -> int64:
    let configured = extra.get('SIGIL_TEST_TIMEOUT', '')
    return configured == '' ? int64(TIMEOUT) * 1000 : int64(configured)

export record TestOutcome:
    filename: string
    name: string
    source: string = ''
    profile: string = ''
    # The number of cases that each property of the run had.
    budget: int64 = 100
    status: Option[int32] = None
    stdout: string = ''
    stderr: string = ''
    message: string = ''
    property: Option[PropertyReport] = None
    observed: CaseRecord = CaseRecord {}

fn exit_message(signal: int32) -> string:
    let label = match signal:
        1 => 'SIGHUP'
        2 => 'SIGINT'
        3 => 'SIGQUIT'
        4 => 'SIGILL'
        6 => 'SIGABRT'
        7 => 'SIGBUS'
        8 => 'SIGFPE'
        9 => 'SIGKILL'
        11 => 'SIGSEGV'
        13 => 'SIGPIPE'
        15 => 'SIGTERM'
        _ => signal.to_string()
    return `killed by signal {label}`

fn test_exit(status: process.ExitStatus) -> int32:
    return status.code ?? -(status.signal ?? 1)

fn describe_exit(status: int32) -> string:
    if status < 0:
        return exit_message(-status)
    return status == 0 ? '' : `exit status {status}`

async fn inherit_streams(program: string, args: list[string],
                         environment: map[string, string]) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, env=environment, stdin=process.Stdio.Null, kill_on_drop=true)
    let status = try await process.wait(child)
    return Ok(ProcessResult { status: status, stdout: [], stderr: [] })

fn process_outcome(filename: string, name: string, result: Result[process.ProcessResult, process.ProcessError]) -> TestOutcome:
    return match result:
        Ok(finished) => finished_outcome(filename, name, finished)
        Err(problem) => TestOutcome { filename: filename, name: name, message: problem.message }

fn finished_outcome(filename: string, name: string, result: process.ProcessResult) -> TestOutcome:
    let status = test_exit(result.status)
    return TestOutcome {
        filename: filename, name: name, status: status, message: describe_exit(status),
        stdout: encoding.from_utf8_lossy(result.stdout), stderr: encoding.from_utf8_lossy(result.stderr),
    }

export async fn run_case(program: string, filename: string, name: string, index: int64, capture: bool,
                          extra: map[string, string] = {}) -> TestOutcome:
    let args = [index.to_string()]
    let slot = extra.get('SIGIL_TEST_SLOT', index.to_string())
    let environment = record_environment(program, slot)
    for key, value in extra:
        environment.set(key, value)
    let task = capture ? process.run(program, args, env=environment) : inherit_streams(program, args, environment)
    let limit = invocation_limit(extra)
    let result = await time.timeout(task, time.milliseconds(float64(limit)))
    let observed = await take_record(program, slot)
    let outcome = match result:
        Ok(finished) => process_outcome(filename, name, finished)
        Err(_) => TestOutcome { filename: filename, name: name,
                                message: limit % 1000 == 0 ? `timed out after {limit // 1000}s` : `timed out after {limit}ms` }
    return recorded(outcome, observed)

fn recorded(outcome: TestOutcome, observed: CaseRecord) -> TestOutcome:
    let stopped = observed.incomplete ? `{outcome.message}; cleanup did not complete` : outcome.message
    return TestOutcome { ...outcome, message: stopped, observed: observed }

export async fn run_property_case(program: string, filename: string, name: string, index: int64, capture: bool,
                                  settings: PropertySettings, failures: FailureFile, candidates: list[list[int64]] = [],
                                  extra: map[string, string] = {}) -> TestOutcome:
    let property = await run_property(program, index, settings, capture, failures, candidates, extra)
    let finished = property.process
    if finished is process.ProcessResult:
        let outcome = finished_outcome(filename, name, finished)
        if property.report.value_failed:
            return TestOutcome { ...outcome, property: property.report, message: 'could not generate valid values' }
        let message = (outcome.message == '' and not property.report.complete ?
                       'the program ended with exit status 0 in the middle of a case' : outcome.message)
        return recorded(TestOutcome { ...outcome, property: property.report, message: message }, property.observed)
    return TestOutcome { filename: filename, name: name, message: property.error, property: property.report }

# A crash, a time limit or a lost process.
export fn ended_abruptly(result: TestOutcome) -> bool:
    let status = result.status
    if status is not int32:
        return true
    # A failed `assert` or contract aborts (signal 6): an ordinary end of a test, not a crash.
    return (status < 0 and status != -6) or result.observed.incomplete or (status == 70 and result.stderr.contains('coverage: cannot record'))

export fn case_passed(result: TestOutcome) -> bool:
    let property = result.property
    return (result.status ?? -1) == 0 and (property is not PropertyReport or property.complete)

export fn report_case(result: TestOutcome) -> None:
    let property = result.property
    let passed = case_passed(result)
    let status = passed ? 'ok' : 'FAILED'
    let cases = passed and property is PropertyReport ? ` ({property.cases} cases)` : ''
    write_report(1, `test {result.name} ... {status}{cases}\n`)
    if passed:
        for line in result.stderr.lines():
            if line.starts_with('note: the search for objects that nothing can reach gave up: '):
                write_report(1, `{line}\n`)
                break

fn report_test_stream(label: string, value: string) -> None:
    if value != '':
        write_report(1, `--- {label} ---\n`)
        write_report(1, value)
        if not value.ends_with('\n'):
            write_report(1, '\n')

# Match shell quoting in the reference runner. The test name is user text.
fn shell_word(text: string) -> string:
    let safe = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_@%+=:,./-'
    for ch in text:
        if not safe.contains(string(ch)):
            let apostrophe = '\''
            let escaped = ''.join([apostrophe, '"', apostrophe, '"', apostrophe])
            return ''.join([apostrophe, text.replace(apostrophe, escaped), apostrophe])
    return text == '' ? '\'\'' : text

fn reproduction(result: TestOutcome, property: PropertyReport) -> string:
    let profile = result.profile == '' ? '' : ` --profile={shell_word(result.profile)}`
    let command = `sigil test {shell_word(result.filename)}{profile} --filter={shell_word(result.name)}`
    if property.solved:
        return `{command} --verify`
    if property.saved:
        return command
    let cases = result.budget != 100 ? ` --cases {result.budget}` : ''
    return `{command} --seed {property.seed}{cases}`

export fn report_case_failure(result: TestOutcome) -> None:
    write_report(1, `\n---- {result.name} ({result.source}) ----\n`)
    let property = result.property
    if property is PropertyReport:
        if property.flaky:
            write_report(1, `flaky: case {property.cases} failed, and passed when it ran again alone\n`)
            write_report(1, 'it may depend on the cases before it, or on something outside the test\n')
        else if property.value_failed:
            write_report(1, `could not generate valid values for case {property.cases}\n`)
            write_report(1, 'give the parameter a generator, as in `port: Port from ports()`\n')
        else if property.held:
            let noun = property.cases == 1 ? 'case' : 'cases'
            write_report(1, `property failed after {property.cases} {noun}; a failed provider or cleanup is not run again\n`)
        else if property.saved:
            write_report(1, 'property failed on the counterexample saved by an earlier run\n')
        else if property.solved:
            write_report(1, 'property failed on a counterexample of the solver\n')
        else:
            let noun = property.cases == 1 ? 'case' : 'cases'
            let times = property.shrinks == 1 ? 'time' : 'times'
            let suffix = property.reproduced ? `, shrunk {property.shrinks} {times}` : ''
            if property.too_large:
                suffix := '; the case is too large to shrink'
            write_report(1, `property failed after {property.cases} {noun}{suffix}\n`)
        let prefix = 'counterexample:'
        for argument in property.counterexample:
            write_report(1, `{prefix} {argument.name} = {argument.text}\n`)
            prefix := '               '
        write_report(1, `reproduce: {reproduction(result, property)}\n`)
    report_test_stream('stdout', result.stdout)
    report_test_stream('stderr', result.stderr)
    write_report(1, `{result.message}\n`)

fn property_json(report: PropertyReport, indent: string) -> string:
    let values: list[string] = []
    for argument in report.counterexample:
        values.append(''.join([json_string(argument.name), ': ', json_string(argument.text)]))
    let example = values.len() == 0 and not report.reproduced ? 'null' : json_block(values, `{indent}  `)
    return json_block([
        ''.join(['"seed": ', report.seed]), ''.join(['"cases": ', report.cases.to_string()]),
        ''.join(['"shrinks": ', report.shrinks.to_string()]), ''.join(['"counterexample": ', example]),
        ''.join(['"flaky": ', report.flaky ? 'true' : 'false']), ''.join(['"saved": ', report.saved ? 'true' : 'false']),
        ''.join(['"solved": ', report.solved ? 'true' : 'false']),
    ], indent)

fn failure_json(failure: TestFailure) -> string:
    return json_block([
        failure.secondary ? '"secondary": true' : '"secondary": false',
        ''.join(['"kind": ', json_string(failure.kind)]), ''.join(['"phase": ', json_string(failure.phase)]),
        ''.join(['"provider": ', json_string(failure.provider)]), ''.join(['"type": ', json_string(failure.type_name)]),
        ''.join(['"message": ', json_string(failure.message)]),
    ], '        ')

fn case_json(result: TestOutcome) -> string:
    let passed = case_passed(result)
    let status = result.status
    let fields = [
        ''.join(['"file": ', json_string(result.filename)]),
        ''.join(['"name": ', json_string(result.name)]),
        passed ? '"status": "pass"' : '"status": "fail"',
        ''.join(['"exit": ', status is int32 ? status.to_string() : 'null']),
        ''.join(['"stdout": ', json_string(result.stdout)]),
        ''.join(['"stderr": ', json_string(result.stderr)]),
        ''.join(['"message": ', passed ? 'null' : json_string(result.message)]),
    ]
    let property = result.property
    if property is PropertyReport:
        fields.append(''.join(['"property": ', property_json(property, '      ')]))
    if result.observed.failures.len() != 0:
        let rows: list[string] = []
        for failure in result.observed.failures:
            rows.append(failure_json(failure))
        fields.append(''.join(['"failures": ', json_block(rows, '      ', '[', ']')]))
    if result.observed.incomplete:
        fields.append('"cleanup": "incomplete"')
    return json_block(fields, '    ')

export fn report_tests(results: list[TestOutcome], diagnostics: list[Diagnostic], filename: string) -> None:
    let rows: list[string] = []
    for outcome in results:
        rows.append(case_json(outcome))
    print(json_block(['"schema": "sigilc.tests/1"', ''.join(['"results": ', json_block(rows, '  ', '[', ']')]),
                      ''.join(['"diagnostics": ', diagnostic_list(filename, diagnostics, '  ')])], ''))
