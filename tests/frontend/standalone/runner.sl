import std.formats.encoding as encoding
import std.system.env as env
import std.system.process as process

record SmokeTest:
    name: string
    command: string
    status: int32
    stdout: string
    diagnostic: string = ''
    stdin: string = ''

fn smoke_cases() -> list[SmokeTest]:
    return [
        SmokeTest { name: 'scalar_arithmetic', command: 'run', status: 0, stdout: '42\n' },
        SmokeTest { name: 'module_resolution', command: 'run', status: 0, stdout: 'native module\n' },
        SmokeTest { name: 'result_conversion', command: 'run', status: 0, stdout: 'native result\nnative error\n' },
        SmokeTest { name: 'line_input', command: 'run', status: 0, stdout: 'Olá\nlinha\nend:\n', stdin: 'Olá\r\nlinha\n' },
        SmokeTest { name: 'variant_catch', command: 'run', status: 0, stdout: 'one\ncleanup\nOk(1)\ncleanup\nErr(Other { cause: 42 })\n' },
        SmokeTest { name: 'suspended_cleanup', command: 'run', status: 0, stdout: 'saved\nsaved\nsaved\n9\n' },
        SmokeTest { name: 'direct_resume', command: 'run', status: 0, stdout: '-4294967294\n' },
        SmokeTest { name: 'forwarded_resume', command: 'run', status: 0, stdout: 'saved\n25\n' },
        SmokeTest { name: 'pipe_worker_result', command: 'run', status: 0, stdout: '1\n' },
        SmokeTest { name: 'captured_field', command: 'run', status: 0, stdout: '7\n6\n3\n4\n7\n' },
        SmokeTest { name: 'captured_postfix', command: 'check', status: 1, stdout: '', diagnostic: 'Cannot assign to captured variable \'value\'' },
        SmokeTest { name: 'captured_junction', command: 'check', status: 1, stdout: '', diagnostic: 'Cannot assign to captured variable \'values\'' },
        SmokeTest { name: 'runtime_overflow', command: 'run', status: 132, stdout: '', diagnostic: 'overflow' },
        SmokeTest { name: 'invalid_return_type', command: 'check', status: 1, stdout: '', diagnostic: 'Cannot return bool from function returning int32' },
    ]

fn matches_diagnostic(stderr: list[byte], diagnostic: string) -> bool:
    if diagnostic == '':
        return stderr.len() == 0
    return match encoding.from_utf8(stderr):
        Ok(message) => message.contains(diagnostic)
        Err(_) => false

fn report(result: process.ProcessResult, test_item: SmokeTest) -> bool:
    let status = result.status.code ?? -1
    let stdout_ok = result.stdout == encoding.utf8(test_item.stdout)
    if status == test_item.status and stdout_ok and matches_diagnostic(result.stderr, test_item.diagnostic):
        print(`ok {test_item.name}`)
        return true
    let details = encoding.from_utf8_lossy(result.stderr)
    let output = encoding.from_utf8_lossy(result.stdout)
    print(`FAIL {test_item.name}: exit {status}, expected {test_item.status}\nstdout:\n{output}\nstderr:\n{details}`)
    return false

async fn run_case(compiler: string, fixture_dir: string, build_dir: string, test_item: SmokeTest) -> bool:
    let source = `{fixture_dir}/{test_item.name}.sl`
    let args: list[string] = [test_item.command]
    if test_item.command == 'run':
        args.append(`--build-dir={build_dir}`)
    args.append(source)
    let result = await process.run(compiler, args, input=encoding.utf8(test_item.stdin))
    return match result:
        Ok(completed) => report(completed, test_item)
        Err(problem) => report_spawn_error(test_item.name, problem)

fn report_spawn_error(name: string, problem: process.ProcessError) -> bool:
    print(`FAIL {name}: {problem.message}`)
    return false

async fn main() -> int32:
    let args = env.args()
    if args.len() != 3:
        print('usage: runner COMPILER FIXTURE_DIR BUILD_DIR')
        return 2
    let failed = false
    for test_item in smoke_cases():
        if not (await run_case(args.get(0), args.get(1), args.get(2), test_item)):
            failed := true
    return failed ? 1 : 0
