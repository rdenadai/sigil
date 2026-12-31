import std.files.fs as fs
import std.files.io as io
import std.files.path as path
import std.formats.encoding as encoding
from cli_help import help_text
from check_command import check_failure
from codegen_errors import CodegenError
from compiler_diagnostics import Diagnostic, SourceFailure, diagnostic_json, diagnostic_text
from formatter_diff import unified_diff
from formatter_layout import format_source
from source_targets import directory_sources, read_target

extern 'C' fn access(filename: string, mode: int32) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn mkdtemp(pattern: ptr[byte]) -> cstring
extern 'C' fn rename(source: string, destination: string) -> int32

const USAGE = 'usage: sigil fmt {--stdin [--format=text|json] | [--check | --diff] [path ...]}'
const INPUT_LIMIT: int64 = 10485760
const WRITE_ACCESS: int32 = 2

class FormatOptions:
    pub sources: list[string] = []
    pub output: string = 'text'
    pub stdin: bool = false
    pub check: bool = false
    pub diff: bool = false
    pub help: bool = false

fn options_from_args(args: list[string]) -> Result[FormatOptions, CodegenError]:
    let options = FormatOptions()
    let positional = false
    let index: int64 = 1
    loop index < args.len():
        let value = args.get(index)
        index += 1
        if not positional and value in ['--help', '-h']:
            options.help := true
            return Ok(options)
        if not positional and value == '--':
            positional := true
        else if not positional and value == '--stdin':
            options.stdin := true
        else if not positional and value == '--check':
            options.check := true
        else if not positional and value == '--diff':
            options.diff := true
        else if not positional and value == '--format' and index < args.len():
            options.output := args.get(index)
            index += 1
        else if not positional and value.starts_with('--format='):
            options.output := value.slice('--format='.len(), value.len())
        else if not positional and value.starts_with('-'):
            return Err(CodegenError { message: `Unknown option '{value}'` })
        else:
            options.sources.append(value)
    if (options.stdin and (options.diff or options.check)) or (options.diff and options.check):
        return Err(CodegenError { message: '--stdin, --check and --diff are mutually exclusive' })
    if options.output not in ['text', 'json']:
        return Err(CodegenError { message: 'Expected --format=text or --format=json' })
    if options.stdin and options.sources.len() != 0:
        return Err(CodegenError { message: '--stdin takes no paths' })
    if not options.stdin and options.output == 'json':
        return Err(CodegenError { message: '--format=json needs --stdin' })
    return Ok(options)

fn read_stdin() -> Result[string, Error]:
    let input = io.stdin()
    let bytes: list[byte] = []
    loop true:
        let chunk = try input.read(16384)
        if chunk is not list[byte]:
            break
        if bytes.len() + chunk.len() > INPUT_LIMIT:
            return Err(CodegenError { message: 'standard input exceeds the 10485760-byte size limit' })
        for value in chunk:
            bytes.append(value)
    return match encoding.from_utf8(bytes):
        Ok(text) => Ok(text)
        Err(issue) => Err(CodegenError { message: `standard input is not valid UTF-8: {issue.message}` })

export fn format_input_packet(args: list[string]) -> Result[string, Error]:
    let reading = match options_from_args(args):
        Ok(options) => options.stdin and not options.help
        Err(_) => false
    if reading:
        return read_stdin()
    return Ok('')

fn writable(filename: string) -> bool:
    unsafe:
        return access(filename, WRITE_ACCESS) == 0

fn stage_folder(filename: string) -> Result[string, CodegenError]:
    let pattern = path.join(path.parent(filename), '.sigil-fmt-XXXXXX')
    let size = encoding.utf8(pattern).len() + 1
    unsafe:
        let memory = calloc(size, 1)
        if not memory.is_null():
            let _ = snprintf(memory, size, '%s', pattern)
            let folder = mkdtemp(memory)
            let name = folder.is_null() ? '' : string(folder)
            free(memory)
            if name != '':
                return Ok(name)
    return Err(CodegenError { message: `Cannot stage '{filename}'` })

fn replace_staged(filename: string, staged: string, formatted: string, mode: int32) -> Result[None, Error]:
    try fs.write_text(staged, formatted, atomic=true)
    try fs.set_mode(staged, mode)
    unsafe:
        if rename(staged, filename) != 0:
            return Err(CodegenError { message: `Cannot replace '{filename}'` })
    return Ok(None)

export fn replace_source(filename: string, formatted: string, mode: int32) -> Result[None, Error]:
    if not writable(filename):
        return Err(CodegenError { message: `cannot write '{filename}': Permission denied` })
    let folder = try stage_folder(filename)
    let result = replace_staged(filename, path.join(folder, 'source'), formatted, mode & 511)
    let _ = fs.remove_dir(folder, recursive=true)
    return result

fn format_file(filename: string, options: FormatOptions) -> Result[int32, Error]:
    let details = try read_target(filename)
    let source = details.text
    let formatted = try format_source(source, filename)
    if formatted == source:
        return Ok(0)
    if options.check:
        print(`would reformat {filename}`)
        return Ok(1)
    if options.diff:
        let _ = try io.stdout().write(unified_diff(filename, source, formatted))
        return Ok(1)
    try replace_source(filename, formatted, details.mode)
    return Ok(0)

fn file_failure(filename: string, problem: Error) -> int32:
    if problem is SourceFailure:
        let _ = io.stderr().write_line(`{filename}: not formatted`)
        let _ = io.stderr().write(diagnostic_text(filename, problem))
        return 1
    return check_failure(filename, 'text', problem)

fn format_target(filename: string, options: FormatOptions) -> int32:
    return match format_file(filename, options):
        Ok(status) => status
        Err(problem) => file_failure(filename, problem)

fn format_path(filename: string, options: FormatOptions) -> int32:
    let directory = match fs.info(filename, follow=false):
        Ok(details) => details.kind == 'directory'
        Err(_) => false
    if not directory:
        return format_target(filename, options)
    let targets = directory_sources(filename)
    return match targets:
        Ok(files) => format_paths(files, options)
        Err(problem) => check_failure(filename, 'text', problem)

fn format_paths(filenames: list[string], options: FormatOptions) -> int32:
    let status: int32 = 0
    for filename in filenames:
        let current = format_path(filename, options)
        if current > status:
            status := current
    return status

fn input_failure(issue: Error, output: string, stage: string) -> int32:
    if output == 'json':
        let entries = [Diagnostic { stage: stage, message: issue.message }]
        if issue is SourceFailure:
            entries := issue.entries
        print(diagnostic_json('<stdin>', '<stdin>', entries))
        return 1
    return check_failure('<stdin>', 'text', issue)

fn format_input(input: string) -> Result[None, Error]:
    let formatted = try format_source(input, '<stdin>')
    let _ = try io.stdout().write(formatted)
    return Ok(None)

fn apply_options(options: FormatOptions, input: Result[string, Error]) -> int32:
    if options.help:
        print(help_text('fmt'))
        return 0
    if options.stdin:
        return match input:
            Err(problem) => input_failure(problem, options.output, 'lexer')
            Ok(text) => match format_input(text):
                Ok(_) => 0
                Err(problem) => input_failure(problem, options.output, 'parser')
    return format_paths(options.sources.len() == 0 ? ['.'] : options.sources, options)

fn format_usage(problem: CodegenError) -> int32:
    let _ = io.stderr().write_line(`Error: {problem.message}.`)
    if problem.message in ['--stdin takes no paths', '--format=json needs --stdin']:
        return 2
    let _ = io.stderr().write_line(USAGE)
    return 2

export fn format_command(args: list[string], input: Result[string, Error]) -> int32:
    return match options_from_args(args):
        Ok(options) => apply_options(options, input)
        Err(problem) => format_usage(problem)
