import std.files.fs as fs
import std.files.io as io
import std.formats.encoding as encoding
import std.system.env as env
import std.system.process as process
from cli_help import help_text
from cli_usage import usage_problem
from analyzer_comptime_worker import raise_stack_limit
from analyzer_graph import analyze_graph
from check_command import check_command, finish_verification, prepare_verification, wants_verification
from codegen_driver import compile_object, emit_object
from codegen_errors import CodegenError
from formatter_command import format_command, format_input_packet
from legacy_command import LegacyRequest, legacy_request
from lexer_core import Token, scan, source_lines
from lint_command import lint_command
from native_build import finish_build, finish_tests, prepare_build, prepare_tests
from package_commands import is_package_command, package_command
from parser_ast import Node
from parser_core import Parser
from version_command import version_text

const COMMANDS = ['run', 'build', 'check', 'test', 'fmt', 'lint', 'new', 'fetch', 'add', 'remove', 'update', 'tree', 'publish']
# The other programs of the compiler call these.
const INTERNAL_COMMANDS = ['legacy', 'parse-wire', 'semantic-wire', 'emit-object', 'compile-object']

fn hex_text(value: string) -> string:
    return encoding.hex(encoding.utf8(value))

fn add_reverse(pending: list[Node], nodes: list[Node]) -> None:
    let count = nodes.len()
    loop count > 0:
        count -= 1
        pending.append(nodes.get(count))

fn write_ast(nodes: list[Node], source: string, tokens: list[Token]) -> Result[None, Error]:
    let output = io.buffer()
    let _ = try output.write_line(hex_text(source))
    # Declarations and aliases can consume names without keeping their tokens in the tree.
    let matrix_name = false
    let refinement_error = false
    for token in tokens:
        if token.kind == 'IDENTIFIER' and token.value == 'Matrix':
            matrix_name := true
        if token.value == 'RefinementError':
            refinement_error := true
    let _ = try output.write_line('\t'.join([nodes.len().to_string(), matrix_name ? '1' : '0', refinement_error ? '1' : '0']))
    let pending: list[Node] = []
    add_reverse(pending, nodes)
    loop pending.len() > 0:
        let node = pending.pop()
        if node is Node:
            let token = node.token
            let fields = [node.kind, hex_text(node.value), token.kind, hex_text(token.value), token.line.to_string(),
                          token.column.to_string(), token.end_column.to_string(), node.children.len().to_string()]
            let _ = try output.write_line('\t'.join(fields))
            add_reverse(pending, node.children)
    let text = try output.text()
    print(text.slice(0, text.len() - 1))
    return Ok(None)

fn write_tokens(tokens: list[Token], include: bool) -> None:
    print(include ? tokens.len() : 0)
    if include:
        for token in tokens:
            print('\t'.join([token.kind, hex_text(token.value), token.line.to_string(), token.column.to_string(),
                              token.end_column.to_string()]))

fn parse_source(source: string, detail: string) -> Result[int32, Error]:
    print('sigil-native-parse/2')
    let scanner = scan(source_lines(source))
    write_tokens(scanner.tokens, detail != 'ast' and scanner.errors.len() == 0)
    if scanner.errors.len() != 0:
        for error in scanner.errors:
            let kind = error.kind == 'IndentationError' ? 'LEX_INDENT' : 'LEX'
            print('\t'.join([kind, error.line.to_string(), error.column.to_string(), error.message]))
        return Ok(1)
    if detail == 'lex':
        return Ok(0)
    let parsed = Parser(scanner.tokens).parse()
    if parsed.errors.len() != 0:
        let ends: map[string, int64] = {}
        for token in scanner.tokens:
            ends.set(`{token.line}:{token.column}`, token.end_column)
        for issue in parsed.errors:
            let token = issue.token
            let end = ends.get(`{token.line}:{token.column}`, 0)
            print('\t'.join(['PARSE_SPAN', token.line.to_string(), token.column.to_string(),
                              end.to_string(), issue.code, hex_text(issue.message), hex_text(issue.help)]))
        return Ok(1)
    try write_ast(parsed.nodes, source, scanner.tokens)
    return Ok(0)

# Read the source before the executor starts. The frontend receives one request per process.
fn input_packet() -> Result[string, Error]:
    let args = env.args()
    if args.len() > 0 and args.get(0) == 'fmt':
        return format_input_packet(args)
    if args.len() != 2 or args.get(0) not in ['parse-wire', 'semantic-wire', 'emit-object']:
        return Ok('')
    return Ok(try io.stdin().read_text())

# First of the work of the compiler, which runs in these module constants.
const stack_raised = raise_stack_limit()
const packet = input_packet()
fn known_command(name: string) -> bool:
    return name in ['build', 'run', 'check', 'test', 'fmt', 'lint', 'legacy', 'parse-wire',
                    'semantic-wire', 'emit-object', 'compile-object', '-h', '--help', '--version'] or is_package_command(name)

fn driver_arguments(args: list[string]) -> list[string]:
    if args.len() == 0:
        return args
    let first = args.get(0)
    # A local file named after a command must not shadow that command.
    if known_command(first):
        return args
    if first.lower().ends_with('.sl') or fs.is_file(first):
        return ['run', ...args]
    return args

const written_args = driver_arguments(env.args())
const legacy = written_args.len() > 0 and written_args.get(0) == 'legacy'
const legacy_call = legacy ? legacy_request(written_args) : LegacyRequest {}
const command_args = legacy ? legacy_call.args : written_args

fn codegen_failure(issue: Error) -> int32:
    print(issue.message)
    return 2

fn object_status(source: string, filename: string, destination: string) -> int32:
    if source.len() > 10485760:
        return codegen_failure(CodegenError { message: 'Native codegen source exceeds the size limit' })
    return match emit_object(source, filename, destination):
        Ok(_) => 0
        Err(issue) => codegen_failure(issue)

fn compile_before_executor() -> int32:
    let args = command_args
    if args.len() == 0 and legacy:
        return legacy_call.status
    if not legacy and (args.len() == 0 or args.get(0) not in INTERNAL_COMMANDS):
        let problem = usage_problem(args, COMMANDS)
        if problem is string:
            let _ = io.stderr().write_line(problem)
            process.exit(2)
    if args.len() == 1 and args.get(0) in ['-h', '--help']:
        print(help_text('sigil'))
        return 0
    if args.len() == 1 and args.get(0) == '--version':
        print(version_text('sigil'))
        return 0
    if not known_command(args.get(0)):
        return 2
    if args.len() > 0 and args.get(0) == 'fmt':
        return format_command(args, packet)
    if args.len() > 0 and args.get(0) == 'lint':
        return lint_command(args)
    if args.len() > 0 and args.get(0) == 'check':
        return wants_verification(args) ? 0 : check_command(args)
    if args.len() > 0 and is_package_command(args.get(0)):
        return package_command(args)
    # Analyze in-memory graphs on the same stack as ordinary check commands.
    if args.len() == 2 and args.get(0) == 'semantic-wire' and args.get(1) == '-':
        let result = match packet:
            Ok(contents) => analyze_graph(contents, in_memory=true)
            Err(issue) => Err(issue)
        return match result:
            Ok(status) => status
            Err(issue) => codegen_failure(issue)
    if args.len() == 2 and args.get(0) == 'emit-object':
        return match packet:
            Ok(source) => object_status(source, '<stdin>', args.get(1))
            Err(issue) => codegen_failure(issue)
    if args.len() != 3 or args.get(0) != 'compile-object':
        return 0
    return match compile_object(args.get(1), args.get(2)):
        Ok(_) => 0
        Err(issue) => codegen_failure(issue)

const project_status = compile_before_executor()
const build_plan = prepare_build(command_args, legacy=legacy)
const test_plan = prepare_tests(command_args)
const verification_plan = prepare_verification(command_args)

async fn main() -> Result[None, Error]:
    let args = command_args
    if args.len() == 0 or (args.len() == 1 and args.get(0) in ['-h', '--help', '--version']):
        process.exit(project_status)
    if args.get(0) == 'check' and wants_verification(args):
        process.exit(await finish_verification(verification_plan))
    if args.get(0) in ['check', 'fmt', 'lint'] or is_package_command(args.get(0)):
        process.exit(project_status)
    if args.len() > 0 and args.get(0) == 'test':
        process.exit(await finish_tests(test_plan))
    if args.len() > 0 and args.get(0) in ['build', 'run']:
        process.exit(await finish_build(build_plan))
    if args.len() == 2:
        let mode = args.get(0)
        let detail = args.get(1)
        if mode == 'parse-wire' and detail in ['ast', 'tokens', 'lex']:
            process.exit(try parse_source(try packet, detail))
        else if mode == 'semantic-wire' and detail == '-':
            process.exit(project_status)
        else if mode == 'emit-object':
            process.exit(project_status)
        else:
            process.exit(2)
    else if args.len() == 3 and args.get(0) == 'compile-object':
        process.exit(project_status)
    else:
        process.exit(2)
    return Ok(None)
