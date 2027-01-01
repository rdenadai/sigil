import std.chrono.time as time
import std.files.fs as fs
import std.files.io as io
from cli_help import help_text
from std.files.io import IoReason
import std.files.path as path
import std.system.env as env
import std.system.process as process
from build_workspace import check_destination, check_library_entry, check_build_source, prepare_directory, temporary_directory
from check_command import check_failure
from codegen_driver import IrFiles, compile_loaded_artifacts, compile_tests, compile_verified_artifacts
from codegen_llvm import llvm_cache_target
from codegen_errors import CodegenError
from command_values import property_number, separate_value
from cli_usage import value_problem
from codegen_libraries import runtime_libraries
from compiler_diagnostics import Diagnostic, SourceFailure, diagnostic_text, write_report
from compiler_dump import write_frontend
from lexer_core import source_lines
from native_linker import command_timeout, invoke_linker
from package_fetch import prepare_packages_for_build
from project_manifest import read_metadata
from source_project import load_project, save_comptime_cache
from source_targets import directory_sources
from source_unit import CompileUnit
from target_platform import archiver_of, compiler_of, family_of, is_host_environment, is_known_family, system_of
from test_properties import PropertySettings, property_failure_file, property_seed, property_signals
from verification_cache import saved_text
from verification_command import needs_strict_verification, property_refutations, verify_source_units
from test_report import TestOutcome, case_passed, report_case, report_case_failure, report_tests, run_case, run_property_case

extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn link(source: string, destination: string) -> int32
extern 'C' fn unlink(filename: string) -> int32
extern 'C' fn rmdir(directory: string) -> int32
extern 'C' fn dprintf(descriptor: int32, format: string, ...) -> int32

const BUILD_USAGE = 'usage: sigil build [--build-dir DIR] [--optimize] [--verbose] [--verify[=remove]] [--emit KIND] [--link-search DIR] [--link-lib NAME] [--link-arg ARG] file'
const RUN_USAGE = 'usage: sigil run [--build-dir DIR] [--optimize] [--verbose] [--link-search DIR] [--link-lib NAME] [--link-arg ARG] file [program arguments]'

const TEST_USAGE = 'usage: sigil test [--build-dir DIR] [--keep-intermediates] [--optimize] [--verify] [--filter TEXT] [--fail-fast] [--no-capture] [--format=text|json] [--cases N] [--seed S] [--max-shrinks N] [--sanitize=address] [--link-search DIR] [--link-lib NAME] [--link-arg ARG] path'

class BuildOptions:
    pub source: string = ''
    pub directory: string = 'build'
    pub optimize: bool = false
    pub verify: bool = false
    pub remove_checks: bool = false
    pub run: bool = false
    pub help: bool = false
    pub search: list[string] = []
    pub libraries: list[string] = []
    pub link_args: list[string] = []
    pub program_args: list[string] = []
    pub emits: list[string] = []
    pub test_filter: string = ''
    pub sanitize: bool = false
    pub sanitizer_archive: string = ''
    pub fail_fast: bool = false
    pub capture: bool = true
    pub output_format: string = 'text'
    pub properties: PropertySettings = PropertySettings {}
    pub keep_intermediates: bool = false
    pub verbose: bool = false
    pub legacy: bool = false
    pub target: string = ''

record BuildArtifact:
    kind: string
    staged: string
    destination: string

record DeferredArtifacts:
    optimized: bool
    library: bool
    header_file: string
    ir_files: IrFiles
    verbose: bool

export class BuildPlan:
    pub status: int32 = 0
    pub work: string = ''
    # Where the answers of the solver are saved; empty when a build takes checks out.
    pub answers: string = ''
    pub saved_answers: string = ''
    pub object_file: string = ''
    pub version_script: string = ''
    pub artifacts: list[BuildArtifact] = []
    pub linker_args: list[string] = []
    pub trailing_args: list[string] = []
    pub program_args: list[string] = []
    pub run: bool = false
    pub legacy_run: bool = false
    pub verification_units: list[CompileUnit] = []
    pub verification_source: string = ''
    pub only_strict_proofs: bool = false
    pub deferred: Option[DeferredArtifacts] = None
    pub target: string = ''

class TestCompilation:
    pub units: list[CompileUnit]
    pub names: list[string]

    fn new(units: list[CompileUnit], names: list[string]):
        self.units = units
        self.names = names

record NativeTestCase:
    index: int64
    name: string
    parameterized: bool

class NativeTestFile:
    pub filename: string
    pub source: string
    # The path as the command line gave it, which the report headers repeat.
    pub written: string = ''
    pub cases: list[NativeTestCase]
    pub build: BuildPlan
    pub verification_units: list[CompileUnit] = []
    pub suggestions: map[string, list[list[int64]]] = {}

    fn new(filename: string, source: string, cases: list[NativeTestCase], build: BuildPlan):
        self.filename = filename
        self.source = source
        self.cases = cases
        self.build = build

export class TestPlan:
    pub status: int32 = 0
    pub tests: list[NativeTestFile] = []
    pub fail_fast: bool = false
    pub capture: bool = true
    pub json: bool = false
    pub report: bool = true
    pub diagnostics: list[Diagnostic] = []
    pub diagnostic_file: string = ''
    pub properties: PropertySettings = PropertySettings {}

fn property_option(options: BuildOptions, flag: string, text: string) -> Result[None, CodegenError]:
    let value = try property_number(flag, text)
    let settings = options.properties
    options.properties := match flag:
        '--seed' => PropertySettings { ...settings, seed: value }
        '--cases' => PropertySettings { ...settings, count: int64(value) }
        _ => PropertySettings { ...settings, max_shrinks: int64(value) }
    return Ok(None)

fn read_options(args: list[string], legacy: bool = false) -> Result[BuildOptions, CodegenError]:
    let options = BuildOptions()
    options.run := args.get(0) == 'run'
    # The runner executes the first artifact even when sigilc requests the header first.
    if options.run:
        options.emits.append('exe')
    let testing = args.get(0) == 'test'
    let index: int64 = 1
    let positional = false
    let arguments_started = false
    loop index < args.len():
        let argument = args.get(index)
        index += 1
        if options.run and options.source != '':
            if positional or arguments_started or argument != '--':
                options.program_args.append(argument)
            arguments_started := true
            continue
        if not positional and argument in ['-h', '--help']:
            options.help := true
            return Ok(options)
        if not positional and argument == '--':
            positional := true
            continue
        if not positional and argument == '--keep-intermediates':
            options.keep_intermediates := true
            continue
        if not positional and testing and argument == '--no-capture':
            options.capture := false
            continue
        if not positional and testing and argument == '--fail-fast':
            options.fail_fast := true
            continue
        if not positional and (legacy or not options.run) and argument == '--verify':
            options.verify := true
            continue
        if not positional and not testing and (legacy or not options.run) and argument == '--verify=remove':
            options.verify := true
            options.remove_checks := true
            continue
        if not positional and argument == '--optimize':
            options.optimize := true
            continue
        if not positional and not testing and argument == '--verbose':
            options.verbose := true
            continue
        if not positional and argument.starts_with('-'):
            let equals = argument.find('=')
            let flag = equals is int64 ? argument.slice(0, equals) : argument
            if testing and flag == '--emit':
                return Err(CodegenError { message: `unrecognized arguments: {argument}` })
            let test_filter = testing and flag == '--filter'
            let test_format = testing and flag == '--format'
            let test_sanitizer = testing and flag == '--sanitize'
            let property_flag = testing and flag in ['--cases', '--seed', '--max-shrinks']
            if not test_filter and not test_format and not test_sanitizer and not property_flag and flag not in ['--build-dir', '--link-search', '--link-lib', '--link-arg', '--emit', '--target']:
                return Err(CodegenError { message: `Unknown option '{flag}'` })
            let value = ''
            if equals is int64:
                value := argument.slice(equals + 1, argument.len())
            else if index < args.len() and separate_value(args.get(index)):
                value := args.get(index)
                index += 1
            else:
                return Err(CodegenError { message: `argument {flag}: expected one argument` })
            if value == '' and not test_filter:
                return Err(CodegenError { message: `Option '{flag}' needs a value` })
            if property_flag:
                try property_option(options, flag, value)
            else if test_format:
                if value not in ['text', 'json']:
                    return Err(CodegenError { message: 'Expected --format=text or --format=json' })
                options.output_format := value
            else if test_sanitizer:
                if value != 'address':
                    return Err(CodegenError { message: `argument --sanitize: invalid choice: '{value}' (choose from 'address')` })
                options.sanitize := true
            else if test_filter:
                options.test_filter := value
            else if flag == '--build-dir':
                options.directory := value
            else if flag == '--link-search':
                options.search.append(`-L{value}`)
            else if flag == '--link-lib':
                options.libraries.append(`-l{value}`)
            else if flag == '--link-arg':
                options.link_args.append(value)
            else if flag == '--target':
                options.target := value
            else if (options.run and not legacy) or value not in ['exe', 'staticlib', 'shared', 'header']:
                return Err(CodegenError { message: 'Expected --emit=exe, --emit=staticlib, --emit=shared or --emit=header for build' })
            else if not options.emits.contains(value):
                options.emits.append(value)
            continue
        if options.source != '':
            return Err(CodegenError { message: `Unexpected argument '{argument}'` })
        options.source := argument
    if options.source == '':
        return Err(CodegenError { message: 'A Sigil source file is required' })
    if options.emits.len() == 0:
        options.emits.append('exe')
    if options.keep_intermediates and (args.get(0) not in ['build', 'test'] or options.emits != ['exe']):
        return Err(CodegenError { message: '--keep-intermediates requires an executable build' })
    if options.emits.contains('exe') and (options.emits.contains('staticlib') or options.emits.contains('shared')):
        return Err(CodegenError { message: '--emit=exe and a library (staticlib, shared) need separate builds' })
    return Ok(options)

fn runtime_archive(sanitize: bool = false) -> Result[string, Error]:
    let variable = sanitize ? 'SIGIL_SANITIZED_RUNTIME_ARCHIVE' : 'SIGIL_RUNTIME_ARCHIVE'
    let configured = env.get(variable) ?? ''
    let filename = configured
    if configured == '':
        let executable = try fs.read_link('/proc/self/exe')
        filename := sanitize ? `{executable}.runtime.asan.a` : `{executable}.runtime.a`
    else:
        filename := try path.absolute(configured)
    if not fs.is_file(filename):
        if sanitize:
            return Err(CodegenError { message: `Sanitized runtime archive '{filename}' is missing. Install the sanitizer archive or set {variable}.` })
        return Err(CodegenError { message: `Runtime archive '{filename}' is missing. Bootstrap with --with-runtime or set SIGIL_RUNTIME_ARCHIVE.` })
    return Ok(filename)

fn cleanup(plan: BuildPlan) -> None:
    unsafe:
        let _ = unlink(plan.object_file)
        let _ = unlink(plan.version_script)
        for artifact in plan.artifacts:
            let _ = unlink(artifact.staged)
        let _ = rmdir(plan.work)

fn failed_compilation(plan: BuildPlan, issue: Error) -> Result[BuildPlan, Error]:
    cleanup(plan)
    return Err(issue)

fn intermediates(plan: BuildPlan, directory: string, name: string, optimized: bool) -> IrFiles:
    let initial = path.join(plan.work, 'out.ll')
    plan.artifacts.append(BuildArtifact { kind: 'intermediate', staged: initial, destination: path.join(directory, `{name}.ll`) })
    plan.artifacts.append(BuildArtifact { kind: 'intermediate', staged: plan.object_file, destination: path.join(directory, `{name}.o`) })
    if optimized:
        let final_ir = path.join(plan.work, 'out_opt.ll')
        plan.artifacts.append(BuildArtifact { kind: 'intermediate', staged: final_ir, destination: path.join(directory, `{name}_opt.ll`) })
        return IrFiles { initial: initial, optimized: final_ir }
    return IrFiles { initial: initial }

fn make_plan(options: BuildOptions, tests: Option[TestCompilation] = None) -> Result[BuildPlan, Error]:
    let builds_object = options.emits != ['header']
    let archive = options.sanitizer_archive
    if builds_object and options.target != '':
        # The driver links the programs of Linux only, so a target of another
        # system is refused before anything is written.
        if system_of(options.target) != 'linux':
            return Err(CodegenError { message: `The compiler builds for Linux targets only; '{options.target}' is not supported yet` })
        if not is_known_family(options.target):
            return Err(CodegenError { message: `LLVM has no target for '{options.target}'` })
        let own = llvm_cache_target()
        if own != '' and family_of(options.target) != family_of(own) and (env.get('SIGIL_RUNTIME_ARCHIVE') ?? '') == '':
            return Err(CodegenError { message: `A build for '{options.target}' needs the runtime archive of that target; set SIGIL_RUNTIME_ARCHIVE` })
        if own != '' and family_of(options.target) == family_of(own) and not is_host_environment(options.target):
            if (env.get('SIGIL_TARGET_CC') ?? '') == '' or (env.get('SIGIL_RUNTIME_ARCHIVE') ?? '') == '':
                return Err(CodegenError { message: `A build for '{options.target}' needs the C compiler and the runtime archive of that target; set SIGIL_TARGET_CC and SIGIL_RUNTIME_ARCHIVE` })
    if builds_object and archive == '':
        archive := try runtime_archive()
    let source = try path.absolute(options.source)
    if tests is None:
        try check_build_source(options.source)
        try prepare_packages_for_build(source)
    let directory = path.join(path.parent(source), options.directory)
    try prepare_directory(directory)
    let work = try temporary_directory(directory)
    let name = tests is TestCompilation ? `{path.stem(source)}.test` : path.stem(source)
    let plan = BuildPlan()
    plan.work := work
    if not options.remove_checks:
        # Whoever could change the saved answers could take a check out of the program.
        plan.answers := path.join(directory, `.{path.stem(source)}.proofs.json`)
        plan.saved_answers := saved_text(plan.answers)
    plan.object_file := builds_object ? path.join(work, 'out.o') : ''
    plan.target := options.target
    plan.run := options.run
    plan.program_args := options.program_args
    let header_file = ''
    let library = options.emits.contains('staticlib') or options.emits.contains('shared')
    for kind in options.emits:
        let filename = match kind:
            'staticlib' => `lib{name}.a`
            'shared' => `lib{name}.so`
            'header' => `{name}.h`
            _ => name
        let temporary = match kind:
            'staticlib' => 'library.a'
            'shared' => 'library.so'
            'header' => 'exports.h'
            _ => 'program'
        let staged = path.join(work, temporary)
        let artifact = BuildArtifact { kind: kind, staged: staged, destination: path.join(directory, filename) }
        plan.artifacts.append(artifact)
        if kind == 'header':
            header_file := staged
        else if kind == 'shared':
            plan.version_script := path.join(work, 'exports.map')
    let ir_files = options.keep_intermediates ? intermediates(plan, directory, name, options.optimize) : IrFiles {}
    let arguments = [plan.object_file, archive]
    if options.sanitize:
        arguments.append('-fsanitize=address,undefined,float-cast-overflow')
        # The linker driver may also compile C sources supplied via --link-arg.
        arguments.append('-fno-sanitize-recover=all')
        arguments.append('-fno-omit-frame-pointer')
        arguments.append('-g')
    for flag in options.search:
        arguments.append(flag)
    for flag in options.libraries:
        arguments.append(flag)
    arguments.append('-Wl,--as-needed')
    plan.linker_args := arguments
    plan.trailing_args := options.link_args
    let cache_object = not options.keep_intermediates and options.emits == ['exe']
    let compiled = (tests is TestCompilation ? compile_tests(tests.units, plan.object_file, tests.names, options.optimize, options.sanitize, ir_files, options.target) :
                    make_artifacts(plan, source, archive, options, library, header_file, ir_files, cache_object))
    let checked: Result[None, Error] = match compiled:
        Ok(_) => validate_artifacts(plan, source)
        Err(issue) => Err(issue)
    return match checked:
        Ok(_) => Ok(plan)
        Err(issue) => failed_compilation(plan, issue)

fn validate_artifacts(plan: BuildPlan, source: string) -> Result[None, Error]:
    for artifact in plan.artifacts:
        try check_destination(source, artifact.destination)
    return Ok(None)

fn make_artifacts(plan: BuildPlan, source: string, archive: string, options: BuildOptions, library: bool,
                  header_file: string, ir_files: IrFiles, cache_object: bool) -> Result[None, Error]:
    let units = try load_project(source)
    if library:
        try check_library_entry(units.get(units.len() - 1).nodes, options.source, options.emits)
    if options.legacy:
        let directory = path.parent(plan.work)
        let name = path.stem(source)
        let tokens = path.join(plan.work, 'tokens.txt')
        let ast = path.join(plan.work, 'ast.txt')
        plan.artifacts.append(BuildArtifact { kind: 'intermediate', staged: tokens, destination: path.join(directory, `{name}_tokens.txt`) })
        plan.artifacts.append(BuildArtifact { kind: 'intermediate', staged: ast, destination: path.join(directory, `{name}_ast.txt`) })
        try write_frontend(units.get(units.len() - 1), tokens, ast)
    if options.verify or needs_strict_verification(units):
        plan.verification_units := units
        plan.verification_source := source
        plan.only_strict_proofs := not options.verify
    if options.remove_checks:
        plan.deferred := DeferredArtifacts {
            optimized: options.optimize, library: library, header_file: header_file, ir_files: ir_files, verbose: options.verbose,
        }
    else:
        try compile_loaded_artifacts(units, source, plan.object_file, options.optimize, library, header_file,
                                     plan.version_script, ir_files, cache_object, verbose=options.verbose,
                                     target=options.target)
    # Caching is optional. A read-only cache cannot invalidate a build.
    let _ = save_comptime_cache(path.parent(plan.work), units)
    for artifact in plan.artifacts:
        if artifact.kind == 'staticlib':
            try fs.copy(archive, artifact.staged)
    return Ok(None)

fn stopped(status: int32) -> BuildPlan:
    let result = BuildPlan()
    result.status := status
    return result

fn help_or_build(options: BuildOptions, legacy: bool) -> BuildPlan:
    options.legacy := legacy
    if options.help:
        print(help_text(options.run ? 'run' : 'build'))
        return stopped(0)
    return match make_plan(options):
        Ok(value) => value
        Err(issue) => stopped(check_failure(options.source, 'text', issue))

fn bad_options(message: string, running: bool) -> BuildPlan:
    let _ = io.stderr().write_line(message)
    let _ = io.stderr().write_line(running ? RUN_USAGE : BUILD_USAGE)
    return stopped(2)

export fn prepare_build(args: list[string], legacy: bool = false) -> BuildPlan:
    if args.len() == 0 or args.get(0) not in ['build', 'run']:
        return stopped(0)
    let plan = match read_options(args, legacy=legacy):
        Ok(options) => help_or_build(options, legacy)
        Err(issue) => bad_options(issue.message, args.get(0) == 'run')
    plan.legacy_run := legacy and plan.run
    return plan

async fn invoke(program: string, args: list[string], legacy: bool = false) -> int32:
    let launched = await process.start(program, args, kill_on_drop=true)
    let status = match launched:
        Ok(child) => await process.wait(child)
        Err(issue) => Err(issue)
    return match status:
        Ok(exit_status) => exit_status.code ?? (legacy ? -(exit_status.signal ?? 0) : 128 + (exit_status.signal ?? 0))
        Err(issue) => report_wait_error(program, issue.message)

fn report_wait_error(program: string, message: string) -> int32:
    unsafe:
        let _ = dprintf(2, 'Error: %s: %s\n', program, message)
    return 1

fn publish(artifact: BuildArtifact) -> int32:
    unsafe:
        if rename(artifact.staged, artifact.destination) != 0:
            return report_wait_error('build', `Could not publish '{artifact.destination}'`)
    return 0

async fn link_artifact(plan: BuildPlan, artifact: BuildArtifact) -> int32:
    if artifact.kind in ['header', 'intermediate']:
        return 0
    if artifact.kind == 'staticlib':
        return await invoke_linker(archiver_of(plan.target, family_of(llvm_cache_target())), ['rcs', artifact.staged, plan.object_file])
    let args: list[string] = []
    for argument in plan.linker_args:
        args.append(argument)
    let flags: list[string] = []
    let status: int32 = 0
    match runtime_libraries(plan.object_file):
        Ok(libraries) => flags := libraries
        Err(issue) => status := report_wait_error('build', issue.message)
    if status != 0:
        return status
    for flag in flags:
        args.append(flag)
    for flag in plan.trailing_args:
        args.append(flag)
    args.append('-Wl,--gc-sections')
    args.append('-lm')
    if artifact.kind == 'shared':
        args.append('-shared')
        args.append('-Xlinker')
        args.append(`--version-script={plan.version_script}`)
    else:
        args.append('-no-pie')
    args.append('-o')
    args.append(artifact.staged)
    return await invoke_linker(compiler_of(plan.target, family_of(llvm_cache_target())), args)

export async fn finish_build(plan: BuildPlan) -> int32:
    if plan.work == '':
        return plan.status
    let status: int32 = 0
    let deferred = plan.deferred
    if plan.verification_units.len() != 0:
        status := await verify_source_units(plan.verification_source, 'text', plan.verification_units,
                                            building=true, only_strict=plan.only_strict_proofs,
                                            removes=deferred is DeferredArtifacts and plan.object_file != '',
                                            answers=plan.answers, saved=plan.saved_answers)
        if status != 0:
            cleanup(plan)
            return status
    if deferred is DeferredArtifacts:
        let compiled = await compile_verified_artifacts(plan.verification_units, plan.verification_source, plan.object_file,
                                                         deferred.optimized, deferred.library, deferred.header_file,
                                                         plan.version_script, deferred.ir_files, verbose=deferred.verbose,
                                                         target=plan.target)
        match compiled:
            Ok(_) => None
            Err(issue) => status := report_wait_error(plan.verification_source, issue.message)
        if status != 0:
            cleanup(plan)
            return status
    for artifact in plan.artifacts:
        status := await link_artifact(plan, artifact)
        if status != 0:
            break
    if status == 0:
        if plan.run:
            let artifact = plan.artifacts.get(0)
            let program = artifact.staged
            for extra in plan.artifacts:
                if extra.kind in ['intermediate', 'header']:
                    status := publish(extra)
                    if status != 0:
                        break
            if status == 0:
                status := await publish_program(artifact)
            if status == 0:
                if plan.legacy_run:
                    let result = await time.timeout(invoke(program, plan.program_args, legacy=true), time.seconds(10.0))
                    status := match result:
                        Ok(code) => code
                        Err(_) => command_timeout(program, plan.program_args, 10)
                else:
                    status := await invoke(program, plan.program_args)
        else:
            for artifact in plan.artifacts:
                status := publish(artifact)
                if status != 0:
                    break
    cleanup(plan)
    return status

async fn publish_program(artifact: BuildArtifact) -> int32:
    let staged = `{artifact.staged}.public`
    # Keep the private executable so a concurrent build can publish to the
    # same destination without changing the program this invocation runs.
    let linked = false
    unsafe:
        linked := link(artifact.staged, staged) == 0
    if not linked:
        let status = await invoke('cp', ['-p', '--', artifact.staged, staged])
        if status != 0:
            return status
    return publish(BuildArtifact { ...artifact, staged: staged })

fn test_source(filename: string) -> Result[bool, Error]:
    if filename.ends_with('_test.sl'):
        return Ok(true)
    let content = try read_metadata(filename, filename, false, document='source')
    if content is not string:
        return Ok(false)
    for line in source_lines(content):
        if line.starts_with('test') and line.len() > 4:
            let tail = line.slice(4, line.len())
            let declaration = tail.trim_start()
            if tail != declaration and declaration.starts_with('\u{27}'):
                return Ok(true)
    return Ok(false)

fn test_target_kind(target: string) -> Result[string, Error]:
    return match fs.info(target, follow=false):
        Err(issue) => issue.reason == IoReason.NotFound ? Ok('missing') : Err(issue)
        Ok(info) => Ok(info.kind)

fn discover_tests(target: string, supplied: string) -> Result[list[string], Error]:
    let kind = try test_target_kind(target)
    if kind == 'missing':
        return Err(CodegenError { message: `No such file or directory: '{supplied}'.` })
    if kind == 'directory':
        let found: list[string] = []
        for filename in try directory_sources(target):
            if try test_source(filename):
                found.append(filename)
        return Ok(found)
    if kind != 'file' or path.extension(target).lower() != '.sl':
        return Err(CodegenError { message: `Expected a regular .sl file or directory: '{target}'` })
    return Ok([target])

# Keep the path of the argument, without the empty and '.' components.
fn written_path(argument: string, relative: string = '') -> string:
    let parts: list[string] = []
    for part in `{argument}/{relative}`.split('/'):
        if part != '' and part != '.':
            parts.append(part)
    let joined = '/'.join(parts)
    if argument.starts_with('/'):
        return `/{joined}`
    return joined == '' ? '.' : joined

fn collect_file(options: BuildOptions, suite: TestPlan, target: string, argument: string) -> Result[None, Error]:
    let source = try path.absolute(options.source)
    try prepare_packages_for_build(source)
    let units = try load_project(source)
    let entry = units.get(units.len() - 1)
    let names: list[string] = []
    let persistent = options.keep_intermediates
    let cases: list[NativeTestCase] = []
    for declaration in entry.nodes:
        if declaration.kind != 'TestDeclaration':
            continue
        # A retained test binary can replay every declaration by its source index,
        # even when this invocation selects only some cases (or none).
        let selected = declaration.value.contains(options.test_filter)
        if selected:
            let parameters = declaration.children.get(0).children.get(0).children
            if parameters.len() != 0:
                persistent := true
            cases.append(NativeTestCase { index: names.len(), name: declaration.value, parameterized: parameters.len() != 0 })
        if selected or options.keep_intermediates:
            names.append(declaration.value)
    if names.len() > 0:
        let directory = options.directory
        if persistent and path.is_absolute(directory) and source != target:
            # Failures and retained binaries share a root, but not a namespace across source folders.
            let relative = path.relative(path.parent(source), target)
            if relative is not string or relative == '..' or relative.starts_with('../'):
                return Err(CodegenError { message: `Test source outside suite: '{source}'` })
            let folder = directory
            try prepare_directory(folder)
            for component in relative.split('/'):
                if component != '' and component != '.':
                    folder := path.join(folder, component)
                    try prepare_directory(folder)
            options.directory := folder
        let plan = try make_plan(options, tests=TestCompilation(units, names))
        let file = NativeTestFile(test_display(source), source, cases, plan)
        let below = source == target ? '' : path.relative(source, target)
        file.written := below is string ? written_path(argument, below) : file.filename
        if options.verify:
            file.verification_units := units
        suite.tests.append(file)
    return Ok(None)

fn collect_tests(options: BuildOptions, suite: TestPlan) -> Result[None, Error]:
    let target = try path.absolute(options.source)
    let directory = options.directory
    let argument = options.source
    for source in try discover_tests(target, argument):
        options.source := source
        options.directory := directory
        try collect_file(options, suite, target, argument)
    return Ok(None)

fn test_option_error(suite: TestPlan, message: string) -> TestPlan:
    if message.starts_with('argument '):
        let _ = io.stderr().write_line(value_problem('test', message))
    else:
        let _ = io.stderr().write_line(message)
        let _ = io.stderr().write_line(TEST_USAGE)
    suite.status := 2
    return suite

fn test_display(filename: string) -> string:
    let cwd_result = path.absolute('.')
    let cwd = match cwd_result:
        Ok(value) => path.normalize(value)
        Err(_) => ''
    let relative = path.relative(filename, cwd)
    return relative is string and relative != '..' and not relative.starts_with('../') ? relative : filename

fn bad_test_source(suite: TestPlan, filename: string, problem: Error) -> int32:
    if problem is SourceFailure:
        let display = test_display(problem.filename)
        if suite.json:
            suite.diagnostics := problem.entries
            suite.diagnostic_file := display
        else:
            let failure = SourceFailure { ...problem, filename: display }
            write_report(2, diagnostic_text(display, failure))
        return 1
    return check_failure(filename, 'text', problem)

fn setup_tests(options: BuildOptions, suite: TestPlan) -> TestPlan:
    if options.help:
        suite.report := false
        print(help_text('test'))
        return suite
    if options.emits != ['exe']:
        return test_option_error(suite, 'Native tests build executables')
    suite.fail_fast := options.fail_fast
    suite.capture := options.capture
    suite.properties := PropertySettings { ...options.properties, seed: property_seed(options.properties.seed),
                                            replay_saved: options.properties.seed == '' }
    if options.output_format == 'json' and not suite.capture:
        let _ = io.stderr().write_line('Error: --no-capture cannot be combined with --format=json')
        suite.status := 1
        return suite
    suite.json := options.output_format == 'json'
    if options.sanitize:
        match runtime_archive(sanitize=true):
            Ok(archive) => options.sanitizer_archive := archive
            Err(problem) => suite.status := bad_test_source(suite, options.source, problem)
        if suite.status != 0:
            return suite
    suite.status := match collect_tests(options, suite):
        Ok(_) => suite.status
        Err(problem) => bad_test_source(suite, options.source, problem)
    if suite.status != 0:
        for item in suite.tests:
            cleanup(item.build)
        suite.tests := []
    return suite

export fn prepare_tests(args: list[string]) -> TestPlan:
    let suite = TestPlan()
    if args.len() == 0 or args.get(0) != 'test':
        return suite
    return match read_options(args):
        Ok(options) => setup_tests(options, suite)
        Err(problem) => test_option_error(suite, problem.message)

async fn find_property_arguments(suite: TestPlan) -> bool:
    for file in suite.tests:
        if file.verification_units.len() == 0:
            continue
        let names: list[string] = []
        for item in file.cases:
            if item.parameterized:
                names.append(item.name)
        let findings = await property_refutations(file.verification_units, names)
        let problem: Option[Diagnostic] = match findings:
            Ok(values) => None
            Err(issue) => issue
        if problem is Diagnostic:
            let diagnostic = Diagnostic { ...problem, filename: file.filename }
            suite.diagnostics.append(diagnostic)
            if not suite.json:
                let failure = SourceFailure { filename: file.filename, message: '', lines: [], entries: [diagnostic] }
                write_report(2, diagnostic_text(file.filename, failure))
            return false
        match findings:
            Ok(values) => file.suggestions := values
            Err(_) => None
        file.verification_units := []
    return true

async fn link_test_files(files: list[NativeTestFile]) -> int32:
    for file in files:
        let executable = file.build.artifacts.get(0)
        let status = await link_artifact(file.build, executable)
        if status != 0:
            return status
        if file.build.artifacts.len() > 1:
            status := await publish_program(executable)
            if status != 0:
                return status
            for artifact in file.build.artifacts:
                if artifact.kind == 'intermediate':
                    status := publish(artifact)
                    if status != 0:
                        return status
    return 0

export async fn finish_tests(suite: TestPlan) -> int32:
    let results: list[TestOutcome] = []
    if suite.status != 0 or not suite.report:
        if suite.json and suite.status != 2:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return suite.status
    if not await find_property_arguments(suite):
        for file in suite.tests:
            cleanup(file.build)
        if suite.json:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return 1
    let linked = await link_test_files(suite.tests)
    if linked != 0:
        for file in suite.tests:
            cleanup(file.build)
        if suite.json:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return linked
    let failures: int64 = 0
    let passed: int64 = 0
    let interrupted: int32 = 0
    for file in suite.tests:
        if interrupted != 0:
            cleanup(file.build)
            continue
        if not suite.json and (not suite.fail_fast or failures == 0):
            let seeds = false
            for item in file.cases:
                seeds := seeds or item.parameterized
            let count = file.cases.len()
            let noun = count == 1 ? 'test' : 'tests'
            let seed = seeds ? ` with seed {suite.properties.seed}` : ''
            write_report(1, `running {count} {noun} from {file.written}{seed}\n`)
        for index in 0..file.cases.len():
            if suite.fail_fast and failures != 0:
                break
            let item = file.cases.get(index)
            let program = file.build.artifacts.get(0).staged
            if item.parameterized:
                let _ = property_signals(true)
            let result = (item.parameterized ?
                await run_property_case(program, file.filename, item.name, item.index, suite.capture, suite.properties,
                                        property_failure_file(path.parent(file.build.work), file.source, item.name),
                                        file.suggestions.get(item.name, [])) :
                await run_case(program, file.filename, item.name, item.index, suite.capture))
            if item.parameterized:
                interrupted := property_signals(false)
                if interrupted != 0:
                    break
            let succeeded = case_passed(result)
            if succeeded:
                passed += 1
            else:
                failures += 1
            if suite.json or not succeeded:
                results.append(TestOutcome { ...result, source: file.written })
            if not suite.json:
                report_case(result)
        cleanup(file.build)
    if interrupted != 0:
        return 128 + interrupted
    if suite.json:
        report_tests(results, suite.diagnostics, suite.diagnostic_file)
    else:
        if failures != 0:
            write_report(1, '\nfailures:\n')
            for failure in results:
                report_case_failure(failure)
        write_report(1, `\n{passed} passed, {failures} failed\n`)
    return failures == 0 ? 0 : 1
