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
const BARRIER = ['.drain', '.shield_begin', '.shield_end', '.cancel_requested', '.interrupted', REPORT,
                 '.test_hold', '.test_hold_task', '.test_drop', '.test_released', '.test_begin', '.test_body',
                 '.test_own', '.test_fixture', '.test_tasks_open', '.test_tasks_close', '.test_enter', '.test_leave',
                 '.test_mark', '.test_reset']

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

# What a failed assertion of a test runs: the release, whose error is secondary.
fn held_release(routine: Routine, at: Token, waits: bool) -> Node:
    let release = routine.hidden(waits ? 'arelease' : 'release')
    let called = call_node(release, at, [])
    let produced = waits ? await_node(called) : called
    let body: list[Node] = []
    let failure = routine.error
    if failure is not Node:
        body.append(produced)
    else:
        let fields = [Node('StringLiteral', routine.name, at, []),
                      Node('StringLiteral', type_text(failure, routine.aliases), at, []),
                      Node('IntegerLiteral', '1', at, []), Node('IntegerLiteral', `{routine.node.token.line}`, at, [])]
        body.append(let_node('.failed', at, [produced]))
        body.append(result_match(name_node('.failed', at), discard_none(at), call_node('.test_fixture', at, fields)))
    let name = routine.hidden(waits ? 'acleanup' : 'cleanup')
    return routine_node(name, at, [], type_node('NONE', at), body, mode=waits ? WAITING : '++')

fn hold(routine: Routine, at: Token, waits: bool) -> list[Node]:
    let cleanup = name_node(routine.hidden(waits ? 'acleanup' : 'cleanup'), at)
    let native = waits ? '.test_hold_task' : '.test_hold'
    return [held_release(routine, at, waits), let_node('.held', at, [call_node(native, at, [cleanup])])]

export fn entering(name: string, at: Token) -> Node:
    return call_node('.test_enter', at, [Node('StringLiteral', name, at, [])])

fn dropped(at: Token) -> Node:
    return call_node('.test_drop', at, [name_node('.held', at)])

fn released(at: Token) -> Node:
    return call_node('.test_released', at, [])

fn succeeded_call(at: Token) -> Node:
    return call_node('.succeeded', at, [name_node('.outcome', at)])

# The end of a synchronous scope: the release follows the body.
fn sync_release(routine: Routine, body: list[Node], suffix: list[Node], at: Token) -> None:
    let owes = suffix.len() != 0
    let failure = routine.error
    if owes:
        body.append(release_function(routine, suffix, at, '++'))
        for statement in hold(routine, at, false):
            body.append(statement)
    else:
        body.append(call_node('.test_leave', at, []))
    body.append(let_node('.outcome', at, [call_node('.body', at, [name_node('.value', at)])]))
    let outcome = return_node(failure is Node ? call_node('Ok', at, [name_node('.outcome', at)]) : name_node('.outcome', at))
    if owes:
        body.append(dropped(at))
        let called = call_node(routine.hidden('release'), at, [])
        if failure is not Node:
            body.append(called)
            body.append(released(at))
        else:
            body.append(let_node('.released', at, [called]))
            body.append(released(at))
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

# The last statement of a scope: the outcome of the body, read in a shielded
# region. A cancel does not drop it here: the caller reports its error.
fn pass_up(routine: Routine, at: Token) -> Node:
    let finished = waited('.pending', at)
    return return_node(routine.error is Node ? call_node('Ok', at, [finished]) : finished)

fn async_release(routine: Routine, body: list[Node], suffix: list[Node], at: Token) -> None:
    let owes = suffix.len() != 0
    if owes:
        body.append(release_function(routine, suffix, at, WAITING))
        for statement in hold(routine, at, true):
            body.append(statement)
    else:
        body.append(call_node('.test_leave', at, []))
    body.append(let_node('.pending', at, [call_node('.body', at, [name_node('.value', at)])]))
    body.append(call_node('.drain', at, [name_node('.pending', at)]))
    if owes:
        body.append(dropped(at))
    body.append(call_node('.shield_begin', at, []))
    if not owes:
        body.append(pass_up(routine, at))
        return
    let failure = routine.error
    body.append(let_node('.releasing', at, [call_node(routine.hidden('arelease'), at, [])]))
    body.append(call_node('.drain', at, [name_node('.releasing', at)]))
    body.append(released(at))
    if failure is not Node:
        # An interrupted release cancels the scope.
        body.append(when_node(asked('.interrupted', at), [call_node('.shield_end', at, []), waited('.releasing', at)]))
        body.append(pass_up(routine, at))
        return
    # An interrupted release cancels a scope that would else succeed.
    let cut = [call_node('.shield_end', at, []), let_node('.cut', at, [waited('.releasing', at)])]
    body.append(when_node(asked('.interrupted', at), [
        let_node('.outcome', at, [waited('.pending', at)]),
        when_node(succeeded_call(at), cut),
        return_node(call_node('Ok', at, [name_node('.outcome', at)])),
    ]))
    body.append(let_node('.released', at, [waited('.releasing', at)]))
    let report = release_report(routine, failure, at)
    let secondary = result_match(name_node('.released', at), discard_none(at), report)
    let kept = [let_node('.kept', at, [waited('.pending', at)]),
                settle_release(name_node('.released', at), release_report(routine, failure, at),
                               call_node('.succeeded', at, [name_node('.kept', at)]), at)]
    body.append(when_node(call_node('.cancel_requested', at, []), [secondary], kept))
    body.append(pass_up(routine, at))

fn acquiring(node: Node) -> None:
    if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
        return
    if node.kind == 'AwaitExpression':
        node.value := '.acquire'
    for child in node.children:
        acquiring(child)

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
    let body: list[Node] = [entering(routine.name, at)]
    let suffix: list[Node] = []
    let handed = false
    for statement in routine.statements():
        if not handed:
            acquiring(statement)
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

fn lost_report(what: string, routine: Routine, failed: string, at: Token) -> Node:
    let line = routine.node.token.line
    let message = `secondary error: {what} '{routine.name}' at line {line} failed with {failed}, and the call was cancelled`
    return call_node(REPORT, at, [Node('StringLiteral', message, at, [])])

fn result_arm(kind: string, pattern: Node, value: Node) -> Node:
    return Node('MatchArm', '', value.token, [Node('ResultPattern', kind, value.token, [pattern]), value])

# What to report of the outcome of a Task that a cancel is about to drop: the
# error of the body of `consumer` and, around it, of the fallible `provider`.
fn lost_match(consumer: Routine, provider: Option[Routine], subject: Node) -> Option[Node]:
    let at = subject.token
    let returned = consumer.returned()
    let body: Option[Node] = None
    if returned is Node and returned.children.len() == 2 and type_text(returned, consumer.aliases).starts_with('Result'):
        let failed = type_text(returned.children.get(1), consumer.aliases)
        body := lost_report('the body of', consumer, failed, at)
    if provider is not Routine:
        if body is not Node:
            return None
        return result_match(subject, discard_none(at), body)
    let failed = provider.error ?? consumer.node
    let setup = lost_report('setup or release of', provider, type_text(failed, provider.aliases), at)
    let inner = discard_none(at)
    if body is Node:
        inner := result_match(name_node('.ok', at), discard_none(at), body)
        inner.kind := 'MatchExpression'
    let succeeded = result_arm('Ok', Node('IdentifierPattern', '.ok', at, []), inner)
    let refused = result_arm('Err', Node('WildcardPattern', '', at, []), setup)
    return Node('MatchStatement', '', at, [subject, succeeded, refused])

# Between the drain of `task` and its await: when a cancel is about to drop an
# error, report it.
export fn lost_check(consumer: Routine, provider: Option[Routine], task: string, at: Token) -> Option[Node]:
    let found = `{task}.lost`
    let matched = lost_match(consumer, provider, name_node(found, at))
    if matched is not Node:
        return None
    let read = [call_node('.shield_begin', at, []), let_node(found, at, [await_node(name_node(task, at))]), matched,
                call_node('.shield_end', at, [])]
    let ended = call_node('.interrupted', at, [name_node(task, at)])
    return when_node(call_node('.cancel_requested', at, []), [when_node(ended, [], read)])
