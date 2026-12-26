import std.files.fs as fs
import std.files.io as io
import std.files.path as path
import std.formats.encoding as encoding
import std.system.env as env
import std.system.process as process
from check_command import check_failure
from codegen_driver import compile_object
from codegen_errors import CodegenError

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn mkdtemp(pattern: ptr[byte]) -> cstring
extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn unlink(filename: string) -> int32
extern 'C' fn rmdir(directory: string) -> int32
extern 'C' fn dprintf(descriptor: int32, format: string, ...) -> int32

const USAGE = 'usage: sigil {build,run} [--build-dir DIR] [--optimize] [link options] file [program arguments]'

class BuildOptions:
    pub source: string = ''
    pub directory: string = 'build'
    pub optimize: bool = false
    pub run: bool = false
    pub help: bool = false
    pub search: list[string] = []
    pub libraries: list[string] = []
    pub link_args: list[string] = []
    pub program_args: list[string] = []

export class BuildPlan:
    pub status: int32 = 0
    pub work: string = ''
    pub temporary_executable: string = ''
    pub object_file: string = ''
    pub destination: string = ''
    pub linker_args: list[string] = []
    pub program_args: list[string] = []
    pub run: bool = false

fn read_options(args: list[string]) -> Result[BuildOptions, CodegenError]:
    let options = BuildOptions()
    options.run := args.get(0) == 'run'
    let index: int64 = 1
    let positional = false
    let arguments_started = false
    loop index < args.len():
        let argument = args.get(index)
        index += 1
        if options.run and options.source != '':
            if arguments_started or argument != '--':
                options.program_args.append(argument)
            arguments_started := true
            continue
        if not positional and argument in ['-h', '--help']:
            options.help := true
            return Ok(options)
        if not positional and argument == '--':
            positional := true
            continue
        if not positional and argument == '--optimize':
            options.optimize := true
            continue
        if not positional and argument.starts_with('-'):
            let equals = argument.find('=')
            let flag = equals is int64 ? argument.slice(0, equals) : argument
            if flag not in ['--build-dir', '--link-search', '--link-lib', '--link-arg', '--emit']:
                return Err(CodegenError { message: `Unknown option '{flag}'` })
            let value = ''
            if equals is int64:
                value := argument.slice(equals + 1, argument.len())
            else if index < args.len():
                value := args.get(index)
                index += 1
            if value == '':
                return Err(CodegenError { message: `Option '{flag}' needs a value` })
            if flag == '--build-dir':
                options.directory := value
            else if flag == '--link-search':
                options.search.append(`-L{value}`)
            else if flag == '--link-lib':
                options.libraries.append(`-l{value}`)
            else if flag == '--link-arg':
                options.link_args.append(value)
            else if options.run or value != 'exe':
                return Err(CodegenError { message: 'Native build currently supports --emit=exe' })
            continue
        if options.source != '':
            return Err(CodegenError { message: `Unexpected argument '{argument}'` })
        options.source := argument
    if options.source == '':
        return Err(CodegenError { message: 'A Sigil source file is required' })
    return Ok(options)

fn temporary_directory(parent: string) -> Result[string, CodegenError]:
    let pattern = path.join(parent, '.sigil-build-XXXXXX')
    let size = encoding.utf8(pattern).len() + 1
    unsafe:
        let memory = calloc(size, 1)
        if memory.is_null():
            return Err(CodegenError { message: 'Could not allocate a build directory name' })
        let _ = snprintf(memory, size, '%s', pattern)
        let created = mkdtemp(memory)
        let directory = created.is_null() ? '' : string(created)
        free(memory)
        if directory == '':
            return Err(CodegenError { message: `Could not create a temporary build directory in '{parent}'` })
        return Ok(directory)

fn runtime_archive() -> Result[string, Error]:
    let configured = env.get('SIGIL_RUNTIME_ARCHIVE') ?? ''
    let filename = configured
    if configured == '':
        let executable = try fs.read_link('/proc/self/exe')
        filename := `{executable}.runtime.a`
    else:
        filename := try path.absolute(configured)
    if not fs.is_file(filename):
        return Err(CodegenError { message: `Runtime archive '{filename}' is missing. Bootstrap with --with-runtime or set SIGIL_RUNTIME_ARCHIVE.` })
    return Ok(filename)

fn cleanup(plan: BuildPlan) -> None:
    unsafe:
        let _ = unlink(plan.object_file)
        let _ = unlink(plan.temporary_executable)
        let _ = rmdir(plan.work)

fn failed_compilation(plan: BuildPlan, source: string, issue: Error) -> BuildPlan:
    cleanup(plan)
    return stopped(check_failure(source, 'text', issue))

fn make_plan(options: BuildOptions) -> Result[BuildPlan, Error]:
    let archive = try runtime_archive()
    let source = try path.absolute(options.source)
    let directory = path.join(path.parent(source), options.directory)
    try fs.make_dir(directory, parents=true)
    let details = try fs.info(directory, follow=false)
    if details.kind != 'directory':
        return Err(CodegenError { message: `Build directory must be a directory: '{directory}'` })
    let work = try temporary_directory(directory)
    let name = path.stem(source)
    let plan = BuildPlan()
    plan.work := work
    plan.object_file := path.join(work, 'out.o')
    plan.temporary_executable := path.join(work, 'program')
    plan.destination := path.join(directory, name)
    plan.run := options.run
    plan.program_args := options.program_args
    let arguments = [plan.object_file, archive]
    for flag in options.search:
        arguments.append(flag)
    for flag in options.libraries:
        arguments.append(flag)
    for flag in ['-Wl,--as-needed', '-luv', '-lssl', '-lcrypto', '-lsqlite3', '-lz', '-pthread', '-ldl', '-lrt']:
        arguments.append(flag)
    for flag in options.link_args:
        arguments.append(flag)
    for flag in ['-Wl,--gc-sections', '-no-pie', '-lm', '-o', plan.temporary_executable]:
        arguments.append(flag)
    plan.linker_args := arguments
    let compiled = match compile_object(source, plan.object_file, optimized=options.optimize):
        Ok(_) => plan
        Err(issue) => failed_compilation(plan, options.source, issue)
    return Ok(compiled)

fn stopped(status: int32) -> BuildPlan:
    let result = BuildPlan()
    result.status := status
    return result

fn help_or_build(options: BuildOptions) -> BuildPlan:
    if options.help:
        print(USAGE)
        return stopped(0)
    return match make_plan(options):
        Ok(value) => value
        Err(issue) => stopped(check_failure(options.source, 'text', issue))

fn bad_options(message: string) -> BuildPlan:
    let _ = io.stderr().write_line(message)
    let _ = io.stderr().write_line(USAGE)
    return stopped(2)

export fn prepare_build(args: list[string]) -> BuildPlan:
    if args.len() == 0 or args.get(0) not in ['build', 'run']:
        return stopped(0)
    return match read_options(args):
        Ok(options) => help_or_build(options)
        Err(issue) => bad_options(issue.message)

async fn invoke(program: string, args: list[string]) -> int32:
    let launched = await process.start(program, args, kill_on_drop=true)
    let status = match launched:
        Ok(child) => await process.wait(child)
        Err(issue) => Err(issue)
    return match status:
        Ok(exit_status) => exit_status.code ?? (128 + (exit_status.signal ?? 0))
        Err(issue) => report_wait_error(program, issue.message)

fn report_wait_error(program: string, message: string) -> int32:
    unsafe:
        let _ = dprintf(2, 'Error: %s: %s\n', program, message)
    return 1

fn publish(plan: BuildPlan) -> int32:
    unsafe:
        if rename(plan.temporary_executable, plan.destination) != 0:
            return report_wait_error('build', `Could not publish '{plan.destination}'`)
    return 0

export async fn finish_build(plan: BuildPlan) -> int32:
    if plan.work == '':
        return plan.status
    let status = await invoke('cc', plan.linker_args)
    if status == 0:
        if plan.run:
            status := await invoke(plan.temporary_executable, plan.program_args)
        else:
            status := publish(plan)
    cleanup(plan)
    return status
