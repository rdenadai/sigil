# Normalize the traditional sigilc flags before the native driver prepares work.
import std.files.io as io
import std.files.path as path
from cli_help import help_text
from command_values import property_number, separate_value
from version_command import version_text

const USAGE = 'usage: sigilc [--check | --test | --run] [options] file [-- program arguments]'

export record LegacyRequest:
    args: list[string] = []
    status: int32 = 0

fn legacy_error(message: string, status: int32 = 1) -> LegacyRequest:
    let _ = io.stderr().write_line(message)
    return LegacyRequest { status: status }

export fn legacy_request(args: list[string]) -> LegacyRequest:
    let source = ''
    let options: list[string] = []
    let check_options: list[string] = []
    let program: list[string] = []
    let checking = false
    let verifying = ''
    let testing = false
    let running = false
    let verbose = false
    let format = 'text'
    let emits: list[string] = []
    let test_flags = false
    let property_flags = false
    let sanitize = false
    let index: int64 = 1
    loop index < args.len():
        let argument = args.get(index)
        index += 1
        if argument == '--':
            for position in index..args.len():
                program.append(args.get(position))
            break
        if argument in ['-h', '--help']:
            print(help_text('sigilc'))
            return LegacyRequest {}
        if argument == '--version':
            print(version_text('sigilc'))
            return LegacyRequest {}
        if argument == '--check':
            checking := true
        else if argument == '--verify' or argument == '--verify=remove':
            verifying := argument
        else if argument == '--test':
            testing := true
        else if argument == '--run':
            running := true
        else if argument in ['--optimize', '--optm']:
            options.append('--optimize')
        else if argument == '--verbose':
            verbose := true
        else if argument in ['--no-capture', '--fail-fast']:
            test_flags := true
            options.append(argument)
        else if argument.starts_with('-'):
            let equals = argument.find('=')
            let flag = equals is int64 ? argument.slice(0, equals) : argument
            let test_option = flag in ['--filter', '--cases', '--seed', '--max-shrinks', '--sanitize']
            if flag not in ['--format', '--build-dir', '--link-search', '--link-lib', '--link-arg', '--emit'] and not test_option:
                return legacy_error(`Unknown sigilc option '{flag}'`, 2)
            if equals is None and (index >= args.len() or not separate_value(args.get(index))):
                return legacy_error(`sigilc: error: argument {flag}: expected one argument`, 2)
            let value = equals is int64 ? argument.slice(equals + 1, argument.len()) : args.get(index)
            index += equals is None ? 1 : 0
            if flag in ['--cases', '--seed', '--max-shrinks']:
                let problem = match property_number(flag, value):
                    Err(issue) => issue.message
                    Ok(_) => ''
                if problem != '':
                    return legacy_error(`sigilc: error: {problem}`, 2)
            if flag == '--sanitize' and value != 'address':
                return legacy_error(`sigilc: error: argument --sanitize: invalid choice: '{value}' (choose from 'address')`, 2)
            if flag == '--format':
                if value not in ['text', 'json']:
                    return legacy_error(`sigilc: error: argument --format: invalid choice: '{value}' (choose from 'text', 'json')`, 2)
                format := value
                check_options := [`--format={value}`]
            else if flag == '--emit':
                if value not in ['exe', 'staticlib', 'shared', 'header']:
                    return legacy_error(`sigilc: error: argument --emit: invalid choice: '{value}' (choose from exe, staticlib, shared, header)`, 2)
                emits.append(value)
            else:
                sanitize := sanitize or flag == '--sanitize'
                test_flags := test_flags or flag == '--filter'
                property_flags := property_flags or flag in ['--cases', '--seed', '--max-shrinks']
                options.append(`{flag}={value}`)
        else if source == '':
            source := argument
        else:
            return legacy_error(USAGE, 2)
    if source == '':
        return legacy_error(USAGE, 2)
    if program.len() > 0 and not running:
        return legacy_error('Error: arguments after -- require --run')
    if verifying == '--verify=remove' and (checking or testing):
        return legacy_error('Error: --verify=remove changes a build; it cannot be combined with --check, --test')
    if testing and (checking or running or emits.len() > 0):
        return legacy_error('Error: --test cannot be combined with --check, --run, --emit')
    if not testing:
        if sanitize:
            return legacy_error('Error: --sanitize requires --test')
        if test_flags:
            return legacy_error('Error: --filter, --no-capture, and --fail-fast require --test')
        if property_flags:
            return legacy_error('Error: --cases, --seed, and --max-shrinks require --test')
    if verifying != '':
        if checking:
            check_options.append(verifying)
        else:
            options.append(verifying)
    if checking and emits.len() > 0:
        return legacy_error('Error: --emit cannot be combined with --check')
    if 'exe' in emits and ('staticlib' in emits or 'shared' in emits):
        return legacy_error('Error: --emit=exe and a library (staticlib, shared) need separate builds')
    if running and emits.len() > 0 and 'exe' not in emits:
        return legacy_error('Error: --run requires --emit=exe')
    if format == 'json' and not checking and not testing:
        return legacy_error('Error: --format=json requires --check or --test')
    if not testing and path.extension(source).lower() != '.sl':
        return legacy_error('Error: Input file must have a .sl extension.')
    let command = [checking ? 'check' : testing ? 'test' : running ? 'run' : 'build']
    if verbose and not checking and not testing:
        options.append('--verbose')
    if testing:
        if format == 'json' and '--no-capture' in options:
            return legacy_error('Error: --no-capture cannot be combined with --format=json')
        options.append('--keep-intermediates')
        options.append(`--format={format}`)
    else:
        for value in emits:
            options.append(`--emit={value}`)
    for option in checking ? check_options : options:
        command.append(option)
    command.append(source)
    if running and not checking and program.len() > 0:
        command.append('--')
        for argument in program:
            command.append(argument)
    return LegacyRequest { args: command }
