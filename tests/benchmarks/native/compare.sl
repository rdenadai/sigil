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
    mode: string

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

async fn sample_build(compiler: string, benchmark: Benchmark, binary: string, variant: string, trial: int64) -> bool:
    let repetition = benchmark.mode == 'build-cold' ? `/{trial}` : ''
    let build_dir = `{benchmark.scratch}/{variant}{repetition}`
    let arguments = ['-f', 'sigil-bench,%U,%S,%e,%M', '--', compiler, 'build', '--optimize',
                     `--build-dir={build_dir}`, benchmark.workload]
    let environment = {'LC_ALL': 'C', 'XDG_CACHE_HOME': `{build_dir}/cache`}
    return match await process.run('/usr/bin/time', arguments, env=environment):
        Ok(result) => await check_build_sample(result, `{build_dir}/{binary}`, benchmark, variant, trial)
        Err(error) => failure('measure build', error.message)

async fn check_build_sample(compilation: process.ProcessResult, program: string, benchmark: Benchmark,
                            variant: string, trial: int64) -> bool:
    let messages = encoding.from_utf8_lossy(compilation.stderr).trim()
    if not process.success(compilation.status):
        return failure('compile', messages)
    let lines = messages.lines()
    if lines.len() == 0:
        return failure('measure build', 'GNU time did not report a sample')
    let metric = lines.get(lines.len() - 1)
    return match await process.run(program, [benchmark.size], env={'LC_ALL': 'C'}):
        Ok(result) => record_build_sample(result, metric, benchmark, variant, trial)
        Err(problem) => failure(variant, problem.message)

fn record_build_sample(result: process.ProcessResult, metric: string, benchmark: Benchmark,
                       variant: string, trial: int64) -> bool:
    if result.stderr.len() != 0:
        return failure(variant, encoding.from_utf8_lossy(result.stderr))
    let sample = process.ProcessResult { ...result, stderr: encoding.utf8(metric) }
    return record_sample(sample, benchmark.expected, variant, trial)

async fn measure_one(benchmark: Benchmark, binary: string, variant: string, trial: int64) -> bool:
    if benchmark.mode == 'run':
        return await sample(`{benchmark.scratch}/{variant}/{binary}`, benchmark, variant, trial)
    let compiler = variant == 'old' ? benchmark.older : benchmark.newer
    return await sample_build(compiler, benchmark, binary, variant, trial)

async fn compare(benchmark: Benchmark, binary: string) -> bool:
    if benchmark.mode == 'run':
        if not await compile_one(benchmark.older, benchmark.workload, `{benchmark.scratch}/old`):
            return false
        if not await compile_one(benchmark.newer, benchmark.workload, `{benchmark.scratch}/new`):
            return false
    print('variant,trial,user_s,system_s,wall_s,peak_kib')
    for trial in 0..=benchmark.repeats:
        let order = trial % 2 == 0 ? ['old', 'new'] : ['new', 'old']
        for variant in order:
            if not await measure_one(benchmark, binary, variant, trial):
                return false
    return true

async fn main() -> int32:
    let args = env.args()
    if args.len() not in [8, 9]:
        print('usage: compare OLD_COMPILER NEW_COMPILER ABS_SOURCE ABS_BUILD_DIR EXE_NAME SIZE EXPECTED REPEATS [run|build-cold|build-warm]')
        return 2
    let repeats = match int64.parse(args.get(7)):
        Ok(value) => value
        Err(_) => 0
    if repeats < 1 or repeats > 1000:
        print('REPEATS must be between 1 and 1000')
        return 2
    let mode = args.len() == 9 ? args.get(8) : 'run'
    if mode not in ['run', 'build-cold', 'build-warm']:
        print('Choose run, build-cold or build-warm.')
        return 2
    let benchmark = Benchmark {
        older: args.get(0), newer: args.get(1), workload: args.get(2), scratch: args.get(3),
        size: args.get(5), expected: args.get(6), repeats: repeats, mode: mode,
    }
    return (await compare(benchmark, args.get(4))) ? 0 : 1
