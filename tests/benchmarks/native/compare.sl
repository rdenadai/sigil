import std.formats.encoding as encoding
import std.system.env as env
import std.system.process as process

record Benchmark:
    older: string
    newer: string
    workload: string
    scratch: string
    size: string
    expected: string
    repeats: int64

fn failure(context: string, details: string) -> bool:
    print(`{context}: {details}`)
    return false

async fn compile_one(compiler: string, workload: string, build_dir: string) -> bool:
    let arguments = ['build', '--optimize', `--build-dir={build_dir}`, workload]
    return match await process.run(compiler, arguments):
        Ok(result) => process.success(result.status) or failure('compile', encoding.from_utf8_lossy(result.stderr))
        Err(error) => failure('compile', error.message)

fn record_sample(result: process.ProcessResult, expected: string, variant: string, trial: int64) -> bool:
    let stderr = encoding.from_utf8_lossy(result.stderr).trim()
    let stdout = encoding.from_utf8_lossy(result.stdout).trim()
    let fields = stderr.split(',')
    if not process.success(result.status) or stdout != expected or not stderr.starts_with('sigil-bench,') or stderr.contains('\n') or fields.len() != 5:
        return failure(variant, `unexpected program result\nstdout:\n{stdout}\nstderr:\n{stderr}`)
    if trial > 0:
        let numbers = ','.join([fields.get(1), fields.get(2), fields.get(3), fields.get(4)])
        print(`{variant},{trial},{numbers}`)
    return true

async fn sample(program: string, benchmark: Benchmark, variant: string, trial: int64) -> bool:
    let arguments = ['-f', 'sigil-bench,%U,%S,%e,%M', program, benchmark.size]
    return match await process.run('/usr/bin/time', arguments, env={'LC_ALL': 'C'}):
        Ok(result) => record_sample(result, benchmark.expected, variant, trial)
        Err(error) => failure('measure', error.message)

async fn compare(benchmark: Benchmark, binary: string) -> bool:
    let older_dir = `{benchmark.scratch}/old`
    let newer_dir = `{benchmark.scratch}/new`
    if not await compile_one(benchmark.older, benchmark.workload, older_dir):
        return false
    if not await compile_one(benchmark.newer, benchmark.workload, newer_dir):
        return false
    let older = `{older_dir}/{binary}`
    let newer = `{newer_dir}/{binary}`
    print('variant,trial,user_s,system_s,wall_s,peak_kib')
    for trial in 0..=benchmark.repeats:
        if trial % 2 == 0:
            if not (await sample(older, benchmark, 'old', trial)):
                return false
            if not (await sample(newer, benchmark, 'new', trial)):
                return false
        else:
            if not (await sample(newer, benchmark, 'new', trial)):
                return false
            if not (await sample(older, benchmark, 'old', trial)):
                return false
    return true

async fn main() -> int32:
    let args = env.args()
    if args.len() != 8:
        print('usage: compare OLD_COMPILER NEW_COMPILER ABS_SOURCE ABS_BUILD_DIR EXE_NAME SIZE EXPECTED REPEATS')
        return 2
    let repeats = match int64.parse(args.get(7)):
        Ok(value) => value
        Err(_) => 0
    if repeats < 1 or repeats > 1000:
        print('REPEATS must be between 1 and 1000')
        return 2
    let benchmark = Benchmark {
        older: args.get(0), newer: args.get(1), workload: args.get(2), scratch: args.get(3),
        size: args.get(5), expected: args.get(6), repeats: repeats,
    }
    return (await compare(benchmark, args.get(4))) ? 0 : 1
