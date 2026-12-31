from injection_model import Routine, type_text
from injection_nodes import name_node, type_node, call_node, return_node, let_node, discard_none
from injection_nodes import routine_node, parameter_node, result_match, WAITING, await_node, when_node
from lexer_core import Token
from parser_ast import Node

# What a module writes for its own resource providers. A provider is compiled
# once, where it is declared: its names resolve there and its positions are
# its own. It takes the rest of the scope as `body` and calls it at the place
# of `yield`.

export const REPORT = '.secondary'
export const TASKS = 'std.concurrent.tasks'
const BARRIER = ['.drain', '.shield_begin', '.shield_end', '.cancel_requested', '.interrupted', REPORT]

fn release_report(routine: Routine, failed: Node, at: Token) -> Node:
    let text = type_text(failed, routine.aliases)
    let message = `secondary error: release of '{routine.name}' at line {routine.node.token.line} failed with {text}`
    return call_node(REPORT, at, [Node('StringLiteral', message, at, [])])

# The body error wins; a release error replaces only a success.
fn settle_release(released: Node, report: Node, succeeded: Node, at: Token) -> Node:
    let secondary = result_match(released, discard_none(at), report)
    let passed = [Node('TryExpression', '', at, [released])]
    return when_node(succeeded, passed, [secondary])

fn release_function(routine: Routine, suffix: list[Node], at: Token, mode: string) -> Node:
    let name = routine.hidden(mode == WAITING ? 'arelease' : 'release')
    let failure = routine.error
    if failure is not Node:
        return routine_node(name, at, [], type_node('NONE', at), suffix, mode=mode)
    suffix.append(return_node(call_node('Ok', at, [discard_none(at)])))
    let returned = type_node('Result', at, [type_node('NONE', at), failure])
    return routine_node(name, at, [], returned, suffix, mode=mode)

fn succeeded_call(at: Token) -> Node:
    return call_node('.succeeded', at, [name_node('.outcome', at)])

# The end of a synchronous scope: the release follows the body.
fn sync_release(routine: Routine, body: list[Node], suffix: list[Node], at: Token) -> None:
    body.append(let_node('.outcome', at, [call_node('.body', at, [name_node('.value', at)])]))
    let failure = routine.error
    let outcome = return_node(failure is Node ? call_node('Ok', at, [name_node('.outcome', at)]) : name_node('.outcome', at))
    if failure is not Node:
        for statement in suffix:
            body.append(statement)
    else if suffix.len() != 0:
        body.append(release_function(routine, suffix, at, '++'))
        body.append(let_node('.released', at, [call_node(routine.hidden('release'), at, [])]))
        let report = release_report(routine, failure, at)
        body.append(settle_release(name_node('.released', at), report, succeeded_call(at), at))
    body.append(outcome)

# The end of an asynchronous scope. The body is a Task of its own, so that
# the release can wait until it has ended, whatever cancels the scope. The
# release is a Task too, which no cancel reaches.
fn waited(name: string, at: Token) -> Node:
    return await_node(name_node(name, at))

fn asked(native: string, at: Token) -> Node:
    return call_node(native, at, [name_node('.releasing', at)])


# A body that had failed when the cancel arrived loses its error to it.
fn lost_error(routine: Routine, at: Token) -> Node:
    let message = `secondary error: a body under '{routine.name}' at line {routine.node.token.line} had failed when it was cancelled`
    let report = call_node(REPORT, at, [Node('StringLiteral', message, at, [])])
    let failed = when_node(call_node('.succeeded', at, [name_node('.last', at)]), [call_node('.cancel_requested', at, [])], [report])
    let read = [let_node('.last', at, [waited('.pending', at)]), failed]
    return when_node(call_node('.interrupted', at, [name_node('.pending', at)]), [], read)

fn async_release(routine: Routine, body: list[Node], suffix: list[Node], at: Token) -> None:
    body.append(let_node('.pending', at, [call_node('.body', at, [name_node('.value', at)])]))
    body.append(call_node('.drain', at, [name_node('.pending', at)]))
    let failure = routine.error
    let release = routine.hidden('arelease')
    if suffix.len() == 0:
        let finished = waited('.pending', at)
        body.append(return_node(failure is Node ? call_node('Ok', at, [finished]) : finished))
        return
    body.append(release_function(routine, suffix, at, WAITING))
    body.append(call_node('.shield_begin', at, []))
    body.append(let_node('.releasing', at, [call_node(release, at, [])]))
    body.append(call_node('.drain', at, [name_node('.releasing', at)]))
    if failure is not Node:
        body.append(call_node('.shield_end', at, []))
        body.append(let_node('.outcome', at, [waited('.pending', at)]))
        # An interrupted release cancels a scope that would else succeed.
        body.append(waited('.releasing', at))
        body.append(return_node(name_node('.outcome', at)))
        return
    # Read the outcome of the release before a pending cancel is delivered.
    let report = release_report(routine, failure, at)
    let cancelled = result_match(name_node('.released', at), discard_none(at), report)
    let early = [let_node('.released', at, [waited('.releasing', at)]),
                 when_node(call_node('.cancel_requested', at, []), [cancelled])]
    body.append(when_node(call_node('.cancel_requested', at, []), [
        when_node(asked('.interrupted', at), [], early),
        lost_error(routine, at),
        call_node('.shield_end', at, []),
        let_node('.first', at, [waited('.pending', at)]),
        return_node(call_node('Ok', at, [name_node('.first', at)])),
    ]))
    body.append(call_node('.shield_end', at, []))
    body.append(let_node('.outcome', at, [waited('.pending', at)]))
    let kept = [let_node('.kept', at, [waited('.releasing', at)]),
                settle_release(name_node('.kept', at), release_report(routine, failure, at), succeeded_call(at), at)]
    let cut = [when_node(succeeded_call(at), [let_node('.cut', at, [waited('.releasing', at)])])]
    body.append(when_node(asked('.interrupted', at), cut, kept))
    body.append(return_node(call_node('Ok', at, [name_node('.outcome', at)])))

# `with(dependencies, body)`, and for a fallible provider also `succeeded`,
# which tells whether the outcome of the body is a success. An asynchronous
# scope uses the variant `awith`, whose body returns a Task.
export fn with_function(routine: Routine, waits: bool) -> Node:
    let at = routine.node.token
    let result = type_node('.R', at)
    let provided = routine.provided_type()
    let parameters: list[Node] = []
    for parameter in routine.parameters():
        parameters.append(parameter)
    let produced = waits ? type_node('Task', at, [result]) : result
    parameters.append(parameter_node('.body', at, type_node('CALLABLE', at, [provided, produced])))
    let body: list[Node] = []
    let suffix: list[Node] = []
    let handed = false
    for statement in routine.statements():
        if statement.kind == 'YieldStatement':
            handed := true
            body.append(let_node('.value', statement.token, [provided, statement.children.get(0)]))
        else if handed:
            suffix.append(statement)
        else:
            body.append(statement)
    if waits:
        async_release(routine, body, suffix, at)
    else:
        sync_release(routine, body, suffix, at)
    let generics = [Node('TypeParameter', '.R', at, [])]
    let mode = waits ? WAITING : '++'
    let name = routine.hidden(waits ? 'awith' : 'with')
    let failure = routine.error
    if failure is not Node:
        return routine_node(name, at, parameters, result, body, generics, mode)
    parameters.append(parameter_node('.succeeded', at, type_node('CALLABLE', at, [result, type_node('BOOL', at)])))
    let returned = type_node('Result', at, [result, failure])
    if waits:
        return routine_node(name, at, parameters, returned, body, generics, mode)
    let run = routine.hidden('run')
    let scoped = [routine_node(run, at, [], returned, body), return_node(call_node(run, at, []))]
    return routine_node(name, at, parameters, returned, scoped, generics)

export fn barrier_import(at: Token) -> Node:
    let items: list[Node] = []
    for name in BARRIER:
        items.append(Node('ImportedName', name, at, []))
    return Node('ImportStatement', TASKS, at, items)

# A provider with no dependencies can be hidden by a parameter of its name.
export fn forwarder(routine: Routine, name: string, callee: string) -> Node:
    let at = routine.node.token
    let call = call_node(callee, at, [])
    let produced = routine.waits() ? await_node(call) : call
    return routine_node(name, at, [], routine.returned(), [return_node(produced)], mode=routine.mode())

export fn exported(declaration: Node) -> Node:
    return Node('ExportDeclaration', 'declaration', declaration.token, [declaration])

export fn type_export(routine: Routine) -> Node:
    let at = routine.node.token
    return exported(Node('TypeAliasDeclaration', routine.hidden('type'), at, [routine.provided_type()]))
