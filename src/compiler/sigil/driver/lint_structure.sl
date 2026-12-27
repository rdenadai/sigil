from compiler_diagnostics import Diagnostic
from lexer_core import Token
from parser_ast import Node

const TERMINATORS = ['ReturnStatement', 'BreakStatement', 'ContinueStatement']
const CLAUSES = ['ElseIfStatement', 'ElseStatement', 'CatchClause', 'FinallyClause', 'MatchArm', 'HandlerClause']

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
