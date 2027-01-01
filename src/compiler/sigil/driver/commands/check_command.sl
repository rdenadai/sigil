import std.files.fs as fs
import std.files.io as io
import std.files.path as path
from cli_help import help_text
from source_project import load_project
from compiler_diagnostics import SourceFailure, diagnostic_json, diagnostic_text
from verification_cache import saved_text
from verification_command import verify_source_units
from source_unit import CompileUnit

const USAGE = 'usage: sigil check [--verify] [--format {text,json}] file'

record CheckRequest:
    filename: string = ''
    format: string = 'text'
    status: int32 = 0


fn command_error(message: string, status: int32) -> int32:
    let _ = io.stderr().write_line(message)
    return status

# Why a source cannot be read at all, in the words of the reference.
export fn input_problem(input: string) -> string:
    return match fs.info(input):
        Ok(details) => details.kind == 'file' ? '' : `Error: File '{input}' is not a regular file.`
        Err(_) => `Error: File '{input}' not found.`

fn check_source(input: string, format: string) -> int32:
    let problem = input_problem(input)
    if problem != '':
        return command_error(problem, 1)
    let filename = path.name(input)
    return match load_project(input, capture_types=false, checking=true):
        Ok(_) => check_success(filename, format)
        Err(issue) => check_failure(input, format, issue)

fn check_success(filename: string, format: string) -> int32:
    if format == 'json':
        print(diagnostic_json(filename, filename, []))
    return 0

export fn check_failure(input: string, format: string, issue: Error) -> int32:
    if issue is SourceFailure:
        let filename = path.name(input)
        let root = path.parent(path.normalize(input))
        let display = failure_filename(input, root, format, issue)
        if format == 'json':
            print(diagnostic_json(filename, display, issue.entries))
            return 0
        let failure = SourceFailure { message: issue.message, filename: display, lines: issue.lines, entries: issue.entries }
        let _ = io.stderr().write(diagnostic_text(filename, failure))
        return 1
    return command_error(`Error: {issue.message}`, 1)

fn failure_filename(input: string, root: string, format: string, issue: SourceFailure) -> string:
    let file = issue.filename
    if file.starts_with('<') and file.contains('>/'):
        return file
    if issue.project_root == '':
        return path.relative(absolute_path(file), absolute_path(root)) ?? file
    let target = absolute_path(input)
    if format == 'json':
        return file == target ? path.name(input) : path.relative(file, issue.project_root) ?? file
    let cwd = match path.absolute('.'):
        Ok(value) => path.normalize(value)
        Err(_) => ''
    let relative = path.relative(file, cwd)
    if relative is string and relative != '..' and not relative.starts_with('../'):
        return relative
    return file

fn absolute_path(name: string) -> string:
    return match path.absolute(name):
        Ok(value) => path.normalize(value)
        Err(_) => name

fn check_request(args: list[string], verifying: bool = false) -> CheckRequest:
    let filename = ''
    let format = 'text'
    let positional = false
    let index: int64 = 1
    loop index < args.len():
        let arg = args.get(index)
        index += 1
        if not positional and (arg == '--help' or arg == '-h'):
            print(help_text('check'))
            return CheckRequest {}
        if not positional and arg == '--':
            positional := true
        else if not positional and arg == '--verify' and verifying:
            continue
        else if not positional and arg == '--format' and index < args.len():
            format := args.get(index)
            index += 1
        else if not positional and arg.starts_with('--format='):
            format := arg.slice('--format='.len(), arg.len())
        else if (not positional and arg.starts_with('-')) or filename != '':
            return CheckRequest { status: command_error(USAGE, 2) }
        else:
            filename := arg
    if filename == '' or (format != 'text' and format != 'json'):
        return CheckRequest { status: command_error(USAGE, 2) }
    return CheckRequest { filename: filename, format: format }

export fn check_command(args: list[string]) -> int32:
    let request = check_request(args)
    return request.filename == '' ? request.status : check_source(request.filename, request.format)

export fn wants_verification(args: list[string]) -> bool:
    for arg in args:
        if arg == '--':
            return false
        if arg == '--verify':
            return true
    return false

export class VerificationPlan:
    pub filename: string = ''
    pub format: string = 'text'
    pub status: int32 = 0
    pub units: list[CompileUnit] = []
    # A check reads what a build saved, and writes nothing.
    pub saved: string = ''

export fn prepare_verification(args: list[string]) -> VerificationPlan:
    let plan = VerificationPlan()
    if args.len() == 0 or args.get(0) != 'check' or not wants_verification(args):
        return plan
    let request = check_request(args, verifying=true)
    if request.filename == '':
        plan.status := request.status
        return plan
    let problem = input_problem(request.filename)
    if problem != '':
        plan.status := command_error(problem, 1)
        return plan
    let loaded = load_project(request.filename, checking=true)
    match loaded:
        Ok(units) => plan.units := units
        Err(issue) => plan.status := check_failure(request.filename, request.format, issue)
    plan.filename := request.filename
    plan.format := request.format
    let build_folder = path.join(path.parent(request.filename), 'build')
    plan.saved := saved_text(path.join(build_folder, `.{path.stem(request.filename)}.proofs.json`))
    return plan

export async fn finish_verification(plan: VerificationPlan) -> int32:
    if plan.units.len() == 0:
        return plan.status
    return await verify_source_units(plan.filename, plan.format, plan.units, saved=plan.saved)
