import std.files.io as io
import std.files.path as path
from source_project import load_project
from compiler_diagnostics import SourceFailure, diagnostic_json, diagnostic_text

const USAGE = 'usage: sigil check [--format {text,json}] file'

fn command_error(message: string, status: int32) -> int32:
    let _ = io.stderr().write_line(message)
    return status

fn check_source(input: string, format: string) -> int32:
    if path.extension(input).lower() != '.sl':
        return command_error('Error: Input file must have a .sl extension.', 1)
    let filename = path.name(input)
    return match load_project(input, capture_types=false):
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
        return path.relative(file, root) ?? file
    let target = match path.absolute(input):
        Ok(value) => path.normalize(value)
        Err(_) => input
    if format == 'json':
        return file == target ? path.name(input) : path.relative(file, issue.project_root) ?? file
    let cwd = match path.absolute('.'):
        Ok(value) => path.normalize(value)
        Err(_) => ''
    let relative = path.relative(file, cwd)
    if relative is string and relative != '..' and not relative.starts_with('../'):
        return relative
    return file

export fn check_command(args: list[string]) -> int32:
    let filename = ''
    let format = 'text'
    let positional = false
    let index: int64 = 1
    loop index < args.len():
        let arg = args.get(index)
        index += 1
        if not positional and (arg == '--help' or arg == '-h'):
            print(USAGE)
            return 0
        if not positional and arg == '--':
            positional := true
        else if not positional and arg == '--format' and index < args.len():
            format := args.get(index)
            index += 1
        else if not positional and arg.starts_with('--format='):
            format := arg.slice('--format='.len(), arg.len())
        else if (not positional and arg.starts_with('-')) or filename != '':
            return command_error(USAGE, 2)
        else:
            filename := arg
    if filename == '' or (format != 'text' and format != 'json'):
        return command_error(USAGE, 2)
    return check_source(filename, format)
