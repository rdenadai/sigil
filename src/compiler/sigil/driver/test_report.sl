import std.chrono.time as time
import std.formats.encoding as encoding
import std.system.process as process
from compiler_diagnostics import Diagnostic, diagnostic_rows, json_string
from test_properties import PropertyReport, PropertySettings, run_property

extern 'C' fn dprintf(descriptor: int32, format: string, ...) -> int32

const TIMEOUT: int32 = 60

export record TestOutcome:
    filename: string
    name: string
    status: Option[int32] = None
    stdout: string = ''
    stderr: string = ''
    message: string = ''
    property: Option[PropertyReport] = None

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

async fn inherit_streams(program: string, args: list[string]) -> Result[process.ProcessResult, process.ProcessError]:
    let child = try await process.start(program, args, stdin=process.Stdio.Null, kill_on_drop=true)
    let status = try await process.wait(child)
    return Ok(process.ProcessResult { status: status, stdout: [], stderr: [] })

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

export async fn run_case(program: string, filename: string, name: string, index: int64, capture: bool) -> TestOutcome:
    let args = [index.to_string()]
    let task = capture ? process.run(program, args) : inherit_streams(program, args)
    let result = await time.timeout(task, time.seconds(float64(TIMEOUT)))
    return match result:
        Ok(finished) => process_outcome(filename, name, finished)
        Err(_) => TestOutcome { filename: filename, name: name, message: `timed out after {TIMEOUT}s` }

export async fn run_property_case(program: string, filename: string, name: string, index: int64, capture: bool,
                                  settings: PropertySettings, failures: string) -> TestOutcome:
    let property = await run_property(program, index, settings, capture, failures)
    let finished = property.process
    if finished is process.ProcessResult:
        let outcome = finished_outcome(filename, name, finished)
        let message = (outcome.message == '' and not property.report.complete ?
                       'property ended before completing its cases' : outcome.message)
        return TestOutcome { ...outcome, property: property.report, message: message }
    return TestOutcome { filename: filename, name: name, message: property.error, property: property.report }

export fn case_passed(result: TestOutcome) -> bool:
    let property = result.property
    return (result.status ?? -1) == 0 and (property is not PropertyReport or property.complete)

fn write_report(descriptor: int32, text: string) -> None:
    if text != '':
        let parts = text.split('\0')
        unsafe:
            for index in 0..parts.len():
                if index != 0:
                    let _ = dprintf(descriptor, '%c', 0)
                let _ = dprintf(descriptor, '%s', parts.get(index))

export fn report_case(result: TestOutcome) -> None:
    let property = result.property
    if case_passed(result):
        if property is PropertyReport:
            write_report(1, `PASS {result.name} ({property.cases} cases)\n`)
        else:
            write_report(1, `PASS {result.name}\n`)
    else:
        let status = result.status
        let description = result.message
        if status is int32 and property is not PropertyReport:
            let code = status < 0 ? 128 - status : status
            description := `exit {code}`
        write_report(1, `FAIL {result.name} ({description})\n`)
        write_report(1, result.stdout)
        write_report(2, result.stderr)
        if property is PropertyReport:
            if property.saved:
                write_report(1, 'property failed on the counterexample saved by an earlier run\n')
            else:
                write_report(1, `property failed after {property.cases} cases with seed {property.seed}\n`)
            for argument in property.counterexample:
                write_report(1, `counterexample: {argument.name} = {argument.text}\n`)

fn property_json(report: PropertyReport) -> string:
    let values: list[string] = []
    for argument in report.counterexample:
        values.append(''.join([json_string(argument.name), ':', json_string(argument.text)]))
    let example = values.len() == 0 ? 'null' : ''.join(['{', ','.join(values), '}'])
    return ''.join([
        '{"seed":', report.seed, ',"cases":', report.cases.to_string(),
        ',"shrinks":', report.shrinks.to_string(), ',"counterexample":', example, ',"flaky":', report.flaky ? 'true' : 'false',
        ',"saved":', report.saved ? 'true' : 'false', ',"solved":false}',
    ])

fn case_json(result: TestOutcome) -> string:
    let passed = case_passed(result)
    let status = result.status
    let fields = [
        ''.join(['"file":', json_string(result.filename)]),
        ''.join(['"name":', json_string(result.name)]),
        passed ? '"status":"pass"' : '"status":"fail"',
        ''.join(['"exit":', status is int32 ? status.to_string() : 'null']),
        ''.join(['"stdout":', json_string(result.stdout)]),
        ''.join(['"stderr":', json_string(result.stderr)]),
        ''.join(['"message":', passed ? 'null' : json_string(result.message)]),
    ]
    let property = result.property
    if property is PropertyReport:
        fields.append(''.join(['"property":', property_json(property)]))
    return ''.join(['{', ','.join(fields), '}'])

export fn report_tests(results: list[TestOutcome], diagnostics: list[Diagnostic], filename: string) -> None:
    let rows: list[string] = []
    for outcome in results:
        rows.append(case_json(outcome))
    print(''.join(['{"schema":"sigilc.tests/1","results":[', ','.join(rows),
                   '],"diagnostics":[', diagnostic_rows(filename, diagnostics), ']}']))
