from analyzer_core import ScalarAnalysis
from compiler_diagnostics import Diagnostic
from lexer_core import Token
from parser_ast import Node

const TERMINATORS = ['ReturnStatement', 'BreakStatement', 'ContinueStatement']
const CLAUSES = ['ElseIfStatement', 'ElseStatement', 'CatchClause', 'FinallyClause', 'MatchArm', 'HandlerClause']
const CALLS = ['CallExpression', 'IndexedCall']
# The calls that make a program answer others until somebody stops it
const SERVERS = ['std.network.net.listen', 'std.network.http.server.serve', 'std.network.http.server.serve_on',
                 'std.network.http.blocking.serve']

fn add_children(stack: list[Node], nodes: list[Node]) -> None:
    let index = nodes.len()
    loop index > 0:
        index -= 1
        stack.append(nodes.get(index))

fn first_token(head: Node) -> Token:
    let pending = [head]
    let first = head.token
    loop pending.len() != 0:
        let node = pending.remove(pending.len() - 1)
        let token = node.token
        if token.line > 0 and (first.line == 0 or token.line < first.line or (token.line == first.line and token.column < first.column)):
            first := token
        add_children(pending, node.children)
    return first

fn unreachable(sequence: list[Node], lines: list[string]) -> Option[Diagnostic]:
    for index in 0..(sequence.len() - 1):
        let statement = sequence.get(index)
        if statement.kind not in TERMINATORS:
            continue
        let next = sequence.get(index + 1)
        if next.kind in CLAUSES:
            return None
        let start = first_token(next)
        if start.line == 0 or start.line > lines.len():
            return None
        let line = lines.get(start.line - 1)
        let keyword = statement.token.kind.lower()
        return Diagnostic {
            stage: 'lint', rule: 'unreachable-code', code: 'L0003', message: 'unreachable code',
            line: start.line, column: line.len() - line.trim_start().len() + 1, end_column: line.trim_end().len() + 1,
            note: ''.join(['`', keyword, '`', ` on line {statement.token.line} leaves the block first`]),
        }
    return None

fn alternatives(head: Node) -> list[Node]:
    let pending = [head]
    let result: list[Node] = []
    loop pending.len() > 0:
        let node = pending.remove(pending.len() - 1)
        if node.kind in ['BindingPattern', 'OrPattern'] and node.children.len() > 0:
            add_children(pending, node.children)
        else:
            result.append(node)
    return result

fn shape(head: Node) -> string:
    let pending = [head]
    let parts: list[string] = []
    loop pending.len() > 0:
        let node = pending.remove(pending.len() - 1)
        if node.kind in ['IdentifierPattern', 'WildcardPattern']:
            parts.append('_')
        else if node.kind == 'RestPattern':
            parts.append('..')
        else if node.kind == 'BindingPattern' and node.children.len() > 0:
            pending.append(node.children.get(0))
        else:
            parts.append(`{node.kind}:{node.value.len()}:{node.value}:{node.children.len()};`)
            add_children(pending, node.children)
    return ''.join(parts)

fn duplicate_arms(matching: Node, findings: list[Diagnostic]) -> None:
    let covered: map[string, int64] = {}
    for arm in matching.children:
        if arm.kind != 'MatchArm' or arm.children.len() == 0:
            continue
        let pattern = arm.children.get(0)
        let candidates = alternatives(pattern)
        let shapes: list[string] = []
        let prior: int64 = 0
        let duplicate = candidates.len() > 0
        for candidate in candidates:
            let key = shape(candidate)
            shapes.append(key)
            let previous = covered.get(key, 0)
            if key == '_' or previous == 0:
                duplicate := false
            if prior == 0 and previous > 0:
                prior := previous
        if duplicate:
            let token = first_token(pattern)
            findings.append(Diagnostic {
                stage: 'lint', rule: 'duplicate-match-arm', code: 'L0005',
                message: 'match arm duplicates an earlier arm and can never match',
                line: token.line, column: token.column,
                note: `the arm on line {prior} matches the same values first`,
            })
        if arm.children.len() == 2:
            for key in shapes:
                if not covered.contains(key):
                    covered.set(key, arm.token.line)

export fn structure_findings(nodes: list[Node], lines: list[string]) -> list[Diagnostic]:
    let pending: list[Node] = []
    let findings: list[Diagnostic] = []
    add_children(pending, nodes)
    loop pending.len() > 0:
        let node = pending.remove(pending.len() - 1)
        if node.kind == 'Block' and node.children.len() > 1:
            let issue = unreachable(node.children, lines)
            if issue is Diagnostic:
                findings.append(issue)
        else if node.kind in ['MatchStatement', 'MatchExpression']:
            duplicate_arms(node, findings)
        add_children(pending, node.children)
    return findings

fn call_position(token: Token) -> string:
    return `{token.line}:{token.column}`

# The call on the right of a pipe.
fn piped_call(target: Node) -> Node:
    let current = target
    loop current.kind == 'ClassMemberAccess' and current.children.len() > 0:
        current := current.children.get(current.children.len() - 1)
    return current

# A module with a server reports its first print. A method with this name does not count.
export fn server_print_findings(nodes: list[Node], analysis: ScalarAnalysis) -> list[Diagnostic]:
    let resolved: map[string, string] = {}
    for item in analysis.annotations:
        if item.kind in CALLS and item.reference_name != '' and not item.reference_module.starts_with('@'):
            resolved.set(call_position(item.token), `{item.reference_module}.{item.reference_name}`)
    let pending: list[Node] = []
    let methods: set[string] = {}
    let serves = false
    let first = Token { kind: '', value: '', line: 0, column: 0, end_column: 0 }
    add_children(pending, nodes)
    loop pending.len() > 0:
        let node = pending.remove(pending.len() - 1)
        if node.kind in ['ClassMemberAccess', 'ReceiverMember'] and node.children.len() > 0:
            methods.add(call_position(node.children.get(node.children.len() - 1).token))
        else if node.kind == 'PipeExpression' and node.children.len() > 1:
            # The analysis places a piped call at the pipe, or at the member that it names.
            let stage = node.children.get(1)
            for token in [node.token, stage.token, piped_call(stage).token]:
                if resolved.get(call_position(token), '') in SERVERS:
                    serves := true
        else if node.kind in CALLS:
            let token = node.token
            let site = call_position(token)
            let target = resolved.get(site, '')
            if target in SERVERS:
                serves := true
            if node.value == 'print' and target == '' and not methods.contains(site):
                if first.line == 0 or token.line < first.line or (token.line == first.line and token.column < first.column):
                    first := token
        # The reference does not look at the default values of parameters.
        if node.kind != 'Parameters':
            add_children(pending, node.children)
    let findings: list[Diagnostic] = []
    if serves and first.line > 0:
        findings.append(Diagnostic {
            stage: 'lint', rule: 'print-in-server', code: 'L0504', message: '`print` in a server can wait in a buffer',
            line: first.line, column: first.column, end_column: first.end_column,
            note: 'into a pipe or a file, the text of a busy or synchronous server arrives late',
            help: 'report with `log.info` of std.system.log',
        })
    return findings
