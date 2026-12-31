from injection_model import Routine, type_text
from injection_nodes import name_node, type_node, call_node, return_node, let_node, discard_none
from injection_nodes import routine_node, parameter_node, result_match
from lexer_core import Token
from parser_ast import Node

# The functions that run one resource provider: setup, the rest of the
# scope as a direct call at the place of `yield`, then the suffix. No
# callable value is passed, so effects are inferred as for any call.

export const REPORT = '.inject.report'
export const INJECT_STDERR = 'sigil_inject_stderr'
export const COPY_COLUMNS: int64 = 100000

# Annotations are keyed by source position, so each copy of the statements
# of a provider needs its own. Positions that slice source text stay.
export fn copied(node: Node, copy: int64) -> Node:
    if copy == 0:
        return node
    let at = node.token
    if node.kind not in ['SourceStart', 'SourceEnd']:
        let shift = copy * COPY_COLUMNS
        let column = at.column + shift
        let end = at.end_column + shift
        at := Token { kind: at.kind, value: at.value, line: at.line, column: column, end_column: end }
    let children: list[Node] = []
    for child in node.children:
        children.append(copied(child, copy))
    return Node(node.kind, node.value, at, children)

# `at` is the hand off of this copy of the provider: two releases never
# share a name or a position.
fn release(routine: Routine, aliases: map[string, Node], name: string, body: list[Node], suffix: list[Node],
           at: Token, failed: Node) -> None:
    let closing = `{name}.release`
    let unit = type_node('NONE', at)
    suffix.append(return_node(call_node('Ok', at, [discard_none(at)])))
    body.append(routine_node(closing, at, [], type_node('Result', at, [unit, failed]), suffix))
    body.append(let_node('.released', at, [call_node(closing, at, [])]))
    let text = type_text(failed, aliases)
    let message = `secondary error: release of '{routine.name}' at line {routine.node.token.line} failed with {text}`
    let report = call_node(REPORT, at, [Node('StringLiteral', message, at, [])])
    let released = name_node('.released', at)
    # The body error wins; a release error replaces only a success.
    let passed = Node('TryExpression', '', at, [released])
    let secondary = result_match(released, discard_none(at), report)
    secondary.kind := 'MatchExpression'
    body.append(result_match(name_node('.outcome', at), passed, secondary))

# `next` is the call of the rest of the scope; it reads `.value`. A
# `returned` of None means that the scope produces nothing.
export fn step_function(routine: Routine, aliases: map[string, Node], name: string, parameters: list[Node],
                        returned: Option[Node], next: Node, copy: int64) -> Node:
    let at = next.token
    let body: list[Node] = []
    let suffix: list[Node] = []
    let handed = false
    let handoff = at
    let provided = routine.provided ?? type_node('NONE', at)
    for statement in routine.statements():
        if statement.kind == 'YieldStatement':
            handed := true
            handoff := copied(statement, copy).token
            let value = copied(statement.children.get(0), copy)
            body.append(let_node('.value', copied(statement, copy).token, [provided, value]))
        else if handed:
            suffix.append(copied(statement, copy))
        else:
            body.append(copied(statement, copy))
    let nothing = returned is not Node or returned.value == 'NONE'
    if nothing:
        body.append(next)
    else:
        body.append(let_node('.outcome', at, [next]))
    let failure = routine.error
    if failure is Node and suffix.len() != 0:
        release(routine, aliases, name, body, suffix, handoff, failure)
    else:
        for statement in suffix:
            body.append(statement)
    if not nothing:
        body.append(return_node(name_node('.outcome', at)))
    return routine_node(name, at, parameters, returned, body)

# Every provider is checked against its own contract, used or not.
export fn check_function(routine: Routine, name: string) -> Node:
    let at = routine.node.token
    let body: list[Node] = []
    let failure = routine.error
    let provided = routine.provided ?? type_node('NONE', at)
    for statement in routine.statements():
        if statement.kind == 'YieldStatement':
            body.append(let_node('.value', statement.token, [provided, statement.children.get(0)]))
        else:
            body.append(statement)
    # Without the annotation a `try` would make the return type a Result.
    let returned = type_node('NONE', at)
    if failure is Node:
        body.append(return_node(call_node('Ok', at, [discard_none(at)])))
        returned := type_node('Result', at, [type_node('NONE', at), failure])
    let parameters: list[Node] = []
    for parameter in routine.parameters():
        parameters.append(parameter)
    return routine_node(name, at, parameters, returned, body)

export fn report_function(at: Token) -> Node:
    let opened = let_node('stream', at, [call_node(INJECT_STDERR, at, [])])
    let write = Node('ClassMemberAccess', 'stream', at, [call_node('write_line', at, [name_node('message', at)])])
    let parameters = [parameter_node('message', at, type_node('STRING', at))]
    return routine_node(REPORT, at, parameters, type_node('NONE', at), [opened, let_node('_', at, [write])])

export fn report_import(at: Token) -> Node:
    let alias = Node('ModuleAlias', INJECT_STDERR, at, [])
    return Node('ImportStatement', 'std.files.io', at, [Node('ImportedName', 'stderr', at, [alias])])
