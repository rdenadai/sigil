from compiler_diagnostics import Diagnostic
from lexer_core import source_lines
from parser_ast import Node
from source_unit import parse_source

record Span:
    start: int64
    end: int64

export record ImportFix:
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

export fn fix_imports(filename: string, text: string, nodes: list[Node], findings: list[Diagnostic]) -> ImportFix:
    let unused: set[string] = {}
    for item in findings:
        if item.rule == 'unused-import':
            unused.add(finding_position(item))
    if unused.len() == 0:
        return ImportFix { text: text, positions: {} }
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
        return ImportFix { text: text, positions: {} }
    let rewritten = '\n'.join(rows)
    let validated = match parse_source(source_lines(rewritten), filename):
        Ok(program) => same_imports(program, expected)
        Err(_) => false
    if not validated:
        return ImportFix { text: text, positions: {} }
    return ImportFix { text: rewritten, positions: positions }
