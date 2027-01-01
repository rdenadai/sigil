# The usage errors of the `sigil` command in the words of the reference, which argparse writes (src/cli/command.py).
# This looks only at the shape of the arguments: which are known, and which are missing. The command checks values.
from cli_help import help_text
from command_values import separate_value

# Whether this is an option of the command, and whether it takes a value: 0 unknown, 1 alone, 2 with a value.
fn option_kind(command: string, flag: string) -> int32:
    let building = command in ['run', 'build', 'test']
    if building and flag in ['--optimize', '--keep-intermediates']:
        return 1
    if building and flag in ['--build-dir', '--link-lib', '--link-search', '--link-arg']:
        return 2
    if command in ['run', 'build'] and flag == '--target':
        return 2
    let alone = match command:
        'run' => ['--verbose']
        'build' => ['--verbose', '--verify', '--verify=remove']
        'check' => ['--verify']
        'test' => ['--no-capture', '--fail-fast', '--verify', '--replay', '--no-replay', '--random-seed', '--cov', '--cov-branch', '--no-cov']
        'fmt' => ['--check', '--diff', '--stdin']
        'lint' => ['--fix']
        'fetch' => ['--locked']
        'publish' => ['--test']
        _ => []
    if flag in alone:
        return 1
    let valued = match command:
        'build' => ['--emit']
        'check' => ['--format']
        'test' => ['--filter', '--cases', '--seed', '--max-shrinks', '--sanitize', '--format', '--jobs', '--profile', '--cov-report', '--cov-fail-under', '--cov-branch-fail-under']
        'fmt' => ['--format']
        'lint' => ['--format']
        'add' => ['--path', '--git', '--registry', '--tag', '--rev', '--version', '--folder']
        'update' => ['--target']
        'publish' => ['--index', '--git', '--yank', '--unyank']
        _ => []
    return flag in valued ? 2 : 0

# The positional argument that the command needs, and how many it takes: -1 for any number.
fn positionals(command: string) -> tuple[string, int64]:
    return match command:
        'run' => ('file', -1)
        'build' => ('file', 1)
        'check' => ('file', 1)
        'test' => ('file', 1)
        'new' => ('folder', 1)
        'add' => ('name', 1)
        'remove' => ('name', 1)
        'fmt' => ('', -1)
        'lint' => ('', -1)
        'update' => ('', -1)
        _ => ('', 1)

fn command_usage(command: string) -> string:
    return help_text(command).split('\n\n').get(0)

fn failure(command: string, message: string) -> string:
    let name = command == 'sigil' ? 'sigil' : `sigil {command}`
    return `{command_usage(command)}\n{name}: error: {message}`

# The text for a value that a command rejects, such as `--seed -1`.
export fn value_problem(command: string, message: string) -> string:
    return failure(command, message)

# The text for standard error when the arguments of a command have a wrong shape.
export fn usage_problem(args: list[string], commands: list[string]) -> Option[string]:
    if args.len() == 0:
        return failure('sigil', 'the following arguments are required: <command>')
    let command = args.get(0)
    if command.starts_with('-'):
        if command in ['-h', '--help'] or (command == '--version' and args.len() == 1):
            return None
        return failure('sigil', 'the following arguments are required: <command>')
    if command not in commands:
        let choices = ', '.join(commands)
        return failure('sigil', `argument <command>: invalid choice: '{command}' (choose from {choices})`)
    let (needed, limit) = positionals(command)
    let found: int64 = 0
    let unknown: list[string] = []
    let literal_rest = false
    let index: int64 = 1
    loop index < args.len():
        let argument = args.get(index)
        index += 1
        if not literal_rest and argument == '--':
            literal_rest := true
            continue
        if literal_rest or separate_value(argument):
            found += 1
            if limit >= 0 and found > limit:
                unknown.append(argument)
            # All arguments after the program of `run` are its own.
            if command == 'run':
                break
            continue
        if argument in ['-h', '--help']:
            return None
        let parts = argument.split('=')
        let flag = argument == '--verify=remove' ? argument : parts.get(0)
        # `--cov` alone, or `--cov=PATH`.
        let kind = command == 'test' and flag == '--cov' and flag != argument ? int32(2) : option_kind(command, flag)
        if kind == 0 or (kind == 1 and flag != argument):
            unknown.append(argument)
        else if kind == 2 and parts.len() == 1:
            if index >= args.len() or not separate_value(args.get(index)):
                return failure(command, `argument {flag}: expected one argument`)
            index += 1
    if needed != '' and found == 0:
        return failure(command, `the following arguments are required: {needed}`)
    if unknown.len() > 0:
        let listed = ' '.join(unknown)
        return failure('sigil', `unrecognized arguments: {listed}`)
    return None
