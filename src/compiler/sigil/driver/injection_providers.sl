from injection_model import Routine, type_text
from injection_nodes import name_node, type_node, call_node, return_node, let_node, discard_none
from injection_nodes import routine_node, parameter_node, result_match
from lexer_core import Token
from parser_ast import Node

# What a module writes for its own resource providers. A provider is compiled
# once, where it is declared: its names resolve there and its positions are
# its own. It takes the rest of the scope as `body` and calls it at the place
# of `yield`.

export const REPORT = '.inject.report'
export const INJECT_STDERR = 'sigil_inject_stderr'

fn release(routine: Routine, body: list[Node], suffix: list[Node], at: Token, failed: Node) -> None:
    let closing = routine.hidden('release')
    let unit = type_node('NONE', at)
    suffix.append(return_node(call_node('Ok', at, [discard_none(at)])))
    body.append(routine_node(closing, at, [], type_node('Result', at, [unit, failed]), suffix))
    body.append(let_node('.released', at, [call_node(closing, at, [])]))
    let text = type_text(failed, routine.aliases)
    let message = `secondary error: release of '{routine.name}' at line {routine.node.token.line} failed with {text}`
    let report = call_node(REPORT, at, [Node('StringLiteral', message, at, [])])
    let released = name_node('.released', at)
    # The body error wins; a release error replaces only a success.
    let secondary = result_match(released, discard_none(at), report)
    let succeeded = call_node('.succeeded', at, [name_node('.outcome', at)])
    let passed = Node('Block', '', at, [Node('TryExpression', '', at, [released])])
    let checked = Node('IfStatement', '', at, [succeeded, passed])
    let otherwise = Node('ElseStatement', '', at, [secondary])
    body.append(Node('ConditionalStatement', '', at, [checked, otherwise]))

# `with(dependencies, body)`, and for a fallible provider also `succeeded`,
# which tells whether the outcome of the body is a success.
export fn with_function(routine: Routine) -> Node:
    let at = routine.node.token
    let result = type_node('.R', at)
    let provided = routine.provided_type()
    let parameters: list[Node] = []
    for parameter in routine.parameters():
        parameters.append(parameter)
    parameters.append(parameter_node('.body', at, type_node('CALLABLE', at, [provided, result])))
    let body: list[Node] = []
    let suffix: list[Node] = []
    let handed = false
    for statement in routine.statements():
        if statement.kind == 'YieldStatement':
            handed := true
            body.append(let_node('.value', statement.token, [provided, statement.children.get(0)]))
            body.append(let_node('.outcome', statement.token, [call_node('.body', at, [name_node('.value', at)])]))
        else if handed:
            suffix.append(statement)
        else:
            body.append(statement)
    let generics = [Node('TypeParameter', '.R', at, [])]
    let outcome = name_node('.outcome', at)
    let failure = routine.error
    if failure is not Node:
        for statement in suffix:
            body.append(statement)
        body.append(return_node(outcome))
        return routine_node(routine.hidden('with'), at, parameters, result, body, generics)
    parameters.append(parameter_node('.succeeded', at, type_node('CALLABLE', at, [result, type_node('BOOL', at)])))
    if suffix.len() != 0:
        release(routine, body, suffix, at, failure)
    body.append(return_node(call_node('Ok', at, [outcome])))
    let returned = type_node('Result', at, [result, failure])
    let run = routine.hidden('run')
    let scoped = [routine_node(run, at, [], returned, body), return_node(call_node(run, at, []))]
    return routine_node(routine.hidden('with'), at, parameters, returned, scoped, generics)

export fn report_function(at: Token) -> Node:
    let opened = let_node('stream', at, [call_node(INJECT_STDERR, at, [])])
    let write = Node('ClassMemberAccess', 'stream', at, [call_node('write_line', at, [name_node('message', at)])])
    let parameters = [parameter_node('message', at, type_node('STRING', at))]
    return routine_node(REPORT, at, parameters, type_node('NONE', at), [opened, let_node('_', at, [write])])

export fn report_import(at: Token) -> Node:
    let alias = Node('ModuleAlias', INJECT_STDERR, at, [])
    return Node('ImportStatement', 'std.files.io', at, [Node('ImportedName', 'stderr', at, [alias])])

# A provider with no dependencies can be hidden by a parameter of its name.
export fn forwarder(routine: Routine, name: string, callee: string) -> Node:
    let at = routine.node.token
    return routine_node(name, at, [], routine.returned(), [return_node(call_node(callee, at, []))])

export fn exported(declaration: Node) -> Node:
    return Node('ExportDeclaration', 'declaration', declaration.token, [declaration])

export fn type_export(routine: Routine) -> Node:
    let at = routine.node.token
    return exported(Node('TypeAliasDeclaration', routine.hidden('type'), at, [routine.provided_type()]))
