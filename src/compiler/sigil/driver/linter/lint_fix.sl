from compiler_diagnostics import Diagnostic
from lexer_core import Token, scan, source_lines
from parser_ast import Node
from source_unit import parse_source

record Span:
    start: int64
    end: int64

export record LintFix:
    text: string
    positions: set[string]

export fn finding_position(issue: Diagnostic) -> string:
    return `{issue.line}:{issue.column}`

fn import_position(node: Node) -> string:
    return `{node.token.line}:{node.token.column}`

fn spelling(node: Node) -> string:
    let alias = node.children.len() == 0 ? '' : node.children.get(0).value
    return `{node.value}\0{alias}`

fn span(line: string, item: Node, row: int64) -> Option[Span]:
    let token = item.token
    let start = token.column - 1
    let stop = token.end_column - 1
    if token.line != row or start < 0 or stop < start or stop > line.len() or line.slice(start, stop) != item.value:
        return None
    let end = stop
    if item.children.len() > 0:
        let alias = item.children.get(0)
        let alias_start = alias.token.column - 1
        end := alias.token.end_column - 1
        if alias.token.line != row or alias_start < stop or end < alias_start or end > line.len():
            return None
        if line.slice(stop, alias_start).trim() != 'as' or line.slice(alias_start, end) != alias.value:
            return None
    return Span { start: start, end: end }

record ImportLine:
    text: string
    positions: set[string]
    kept: list[string]

fn fix_statement(line: string, statement: Node, unused: set[string]) -> ImportLine:
    let candidates = statement.children
    let marks: list[bool] = []
    let positions: set[string] = {}
    let kept: list[string] = []
    let spans: list[Span] = []
    let row = candidates.get(0).token.line
    let last: int64 = -1
    for index in 0..candidates.len():
        let name = candidates.get(index)
        let target = span(line, name, row)
        if target is not Span:
            return ImportLine { text: line, positions: {}, kept: [] }
        spans.append(target)
        let place = import_position(name)
        let removing = unused.contains(place)
        marks.append(removing)
        if removing:
            positions.add(place)
        else:
            last := index
            kept.append(spelling(name))
    if last < 0 or positions.len() == 0:
        return ImportLine { text: line, positions: {}, kept: [] }
    let offset: int64 = 0
    let parts: list[string] = []
    for index in 0..last:
        if marks.get(index):
            let start = spans.get(index).start
            parts.append(line.slice(offset, start))
            offset := spans.get(index + 1).start
    if last != candidates.len() - 1:
        parts.append(line.slice(offset, spans.get(last).end))
        offset := spans.get(candidates.len() - 1).end
    parts.append(line.slice(offset, line.len()))
    return ImportLine { text: ''.join(parts), positions: positions, kept: kept }

fn imports(nodes: list[Node]) -> map[int64, list[string]]:
    let names: map[int64, list[string]] = {}
    for statement in nodes:
        if statement.kind == 'ImportStatement' and statement.token.kind == 'FROM' and statement.children.len() > 0:
            let items = [statement.value]
            for child in statement.children:
                items.append(spelling(child))
            names.set(statement.token.line, items)
    return names

fn same_imports(program: list[Node], expected: map[int64, list[string]]) -> bool:
    let actual = imports(program)
    if actual.len() != expected.len():
        return false
    for row in expected.keys():
        if actual.get(row, []) != expected.get(row, []):
            return false
    return true

export fn fix_imports(filename: string, text: string, nodes: list[Node], findings: list[Diagnostic]) -> LintFix:
    let unused: set[string] = {}
    for item in findings:
        if item.rule == 'unused-import':
            unused.add(finding_position(item))
    if unused.len() == 0:
        return LintFix { text: text, positions: {} }
    let expected = imports(nodes)
    let rows = text.split('\n')
    let positions: set[string] = {}
    for statement in nodes:
        if statement.kind == 'ImportStatement' and statement.token.kind == 'FROM' and statement.children.len() > 0:
            let row = statement.token.line
            let change = fix_statement(rows.get(row - 1), statement, unused)
            if change.positions.len() > 0:
                rows.set(row - 1, change.text)
                let kept = [statement.value]
                for name in change.kept:
                    kept.append(name)
                expected.set(row, kept)
                for position in change.positions:
                    positions.add(position)
    if positions.len() == 0:
        return LintFix { text: text, positions: {} }
    let rewritten = '\n'.join(rows)
    let validated = match parse_source(source_lines(rewritten), filename):
        Ok(program) => same_imports(program, expected)
        Err(_) => false
    if not validated:
        return LintFix { text: text, positions: {} }
    return LintFix { text: rewritten, positions: positions }

fn call_end(tokens: list[Token], start: int64) -> Option[int64]:
    let depth: int64 = 0
    for index in start..tokens.len():
        let kind = tokens.get(index).kind
        if kind in ['(', '[']:
            depth += 1
        else if kind in [')', ']']:
            depth -= 1
            if depth == 0 and kind == ')':
                return index
            if depth < 0:
                return None
        else if depth == 0 and kind in ['NEWLINE', 'EOF']:
            return None
    return None

fn call_offsets(text: string, lines: list[string]) -> list[int64]:
    let raw = text.split('\n')
    let positions: list[int64] = []
    let offset: int64 = 0
    for index in 0..lines.len():
        let line = raw.get(index, '')
        let content = lines.get(index)
        if line != content and line != `{content}\r`:
            return []
        positions.append(offset)
        offset += line.len() + 1
    return positions

export fn fix_calls(text: string, findings: list[Diagnostic]) -> LintFix:
    let candidates: set[string] = {}
    for item in findings:
        if item.rule == 'comptime-candidate':
            candidates.add(finding_position(item))
    let original = LintFix { text: text, positions: {} }
    if candidates.len() == 0:
        return original
    let lines = source_lines(text)
    let starts = call_offsets(text, lines)
    if starts.len() == 0:
        return original
    let tokens = scan(lines).tokens
    let inserts: map[int64, string] = {}
    let fixed: set[string] = {}
    for index in 0..tokens.len():
        let first = tokens.get(index)
        let place = `{first.line}:{first.column}`
        if first.kind != 'IDENTIFIER' or not candidates.contains(place):
            continue
        let end = call_end(tokens, index)
        if end is not int64:
            continue
        let last = tokens.get(end)
        let start = starts.get(first.line - 1) + first.column - 1
        let stop = starts.get(last.line - 1) + last.end_column - 1
        if text.slice(start, start + first.value.len()) != first.value or text.slice(stop - 1, stop) != ')':
            continue
        let following = tokens.get(end + 1, last)
        let wrap = following.kind in ['.', '?.', '[', '(', '**']
        inserts.set(start, wrap ? '(comptime ' : 'comptime ')
        if wrap:
            inserts.set(stop, ')')
        fixed.add(place)
    let pieces: list[string] = []
    let ordered = inserts.keys()
    ordered.sort()
    let cursor: int64 = 0
    for position in ordered:
        pieces.append(text.slice(cursor, position))
        pieces.append(inserts.get(position, ''))
        cursor := position
    pieces.append(text.slice(cursor, text.len()))
    return LintFix { text: ''.join(pieces), positions: fixed }
