from codegen_errors import CodegenError
from formatter_spacing import format_code, layout_token
from lexer_core import Token, scan, source_lines
from source_unit import parse_source

const OPEN = ['(', '[', '{']
const CLOSE = [')', ']', '}']
const OFF = '# sigil-fmt: off'
const ON = '# sigil-fmt: on'

record IndentLevel:
    width: int64 = 0
    level: int64 = 0
    brackets: int64 = 0

record CodeLine:
    level: int64 = 0
    width: int64 = 0
    depth: int64 = 0
    previous_kind: string = ''

fn tokens_by_line(tokens: list[Token]) -> map[int64, list[Token]]:
    let lines: map[int64, list[Token]] = {}
    for token in tokens:
        if not layout_token(token):
            if not (token.line in lines):
                lines.set(token.line, [])
            lines.get(token.line, []).append(token)
    return lines

fn block_base(stack: list[IndentLevel]) -> int64:
    let index = stack.len() - 1
    loop stack.get(index).brackets < 0:
        index -= 1
    return stack.get(index).brackets

fn code_layout(tokens: list[Token]) -> map[int64, CodeLine]:
    let positions: map[int64, CodeLine] = {}
    let stack = [IndentLevel {}]
    let headers: list[IndentLevel] = []
    let brackets: int64 = 0
    let limit: int64 = -1
    let previous_kind = ''
    for token in tokens:
        let top = stack.get(stack.len() - 1)
        if token.kind == 'INDENT':
            let width = token.value.len()
            loop top.brackets < 0 and (brackets == 0 or top.width >= width):
                let _ = stack.pop()
                top := stack.get(stack.len() - 1)
            let level = top.level
            loop headers.len() > 0 and headers.get(headers.len() - 1).brackets >= brackets:
                let header = headers.pop() ?? IndentLevel {}
                if header.level > level:
                    level := header.level
            stack.append(IndentLevel { width: width, level: level + 1, brackets: brackets })
        else if token.kind == 'DEDENT':
            loop top.brackets < 0:
                let _ = stack.pop()
                top := stack.get(stack.len() - 1)
            let _ = stack.pop()
            if not (token.line in positions):
                limit := top.level - 1
        else if not layout_token(token):
            if not (token.line in positions):
                let width = token.column - 1
                let base = block_base(stack)
                loop top.brackets < 0 and (brackets == base or top.width > width):
                    let _ = stack.pop()
                    top := stack.get(stack.len() - 1)
                if brackets > base and width > top.width:
                    let next = top.level + 1
                    let level = limit >= 0 and limit < next ? limit : next
                    top := IndentLevel { width: width, level: level, brackets: -1 }
                    stack.append(top)
                let depth = brackets > base ? brackets - base : 0
                positions.set(token.line, CodeLine {
                    level: top.level, width: width, depth: depth,
                    previous_kind: depth > 0 ? previous_kind : '',
                })
                limit := -1
            if token.kind in ['MATCH', 'HANDLE']:
                headers.append(IndentLevel { level: positions.get(token.line, CodeLine {}).level, brackets: brackets })
            if token.kind in OPEN:
                brackets += 1
            else if token.kind in CLOSE:
                brackets -= 1
            previous_kind := token.kind
    return positions

fn next_code_lines(positions: map[int64, CodeLine], count: int64) -> map[int64, CodeLine]:
    let following: map[int64, CodeLine] = {}
    let next = CodeLine { width: -1 }
    let index = count
    loop index > 0:
        index -= 1
        following.set(index + 1, next)
        next := positions.get(index + 1, next)
    return following

fn comment_level(width: int64, stack: list[int64], next: CodeLine) -> int64:
    let level: int64 = 0
    for index in 0..stack.len():
        if stack.get(index) <= width:
            level := index
    if next.width >= 0 and next.width <= width and next.level > level:
        level := next.level
    return level

fn render_lines(lines: list[string], tokens: list[Token]) -> string:
    let code = tokens_by_line(tokens)
    let positions = code_layout(tokens)
    let following = next_code_lines(positions, lines.len())
    let output: list[string] = []
    let stack: list[int64] = []
    let blank: int64 = 0
    let disabled = false
    for index in 0..lines.len():
        let line = lines.get(index)
        let stripped = line.trim()
        if stripped == '':
            if disabled:
                output.append(line)
            else:
                blank += 1
            continue
        let number = index + 1
        let level: int64 = 0
        let body = stripped
        if number in positions:
            let position = positions.get(number, CodeLine {})
            level := position.level
            loop stack.len() > level:
                let _ = stack.pop()
            stack.append(position.width)
            body := (disabled
                ? line.slice(position.width, line.len())
                : format_code(line, code.get(number, []), position.depth, position.previous_kind))
        else:
            let leading = line.trim_start()
            let width = line.len() - leading.len()
            level := comment_level(width, stack, following.get(number, CodeLine { width: -1 }))
            disabled := disabled and stripped != ON
            body := disabled ? leading : stripped
        if output.len() > 0 and blank > 0:
            output.append('')
            if level == 0 and blank > 1:
                output.append('')
        blank := 0
        output.append(''.join(['    '.repeat(level), body]))
        disabled := disabled or stripped == OFF
    if output.len() > 0:
        output.append('')
    return '\n'.join(output)

fn signature(lines: list[string], tokens: list[Token]) -> list[string]:
    let result: list[string] = []
    let previous = 'NEWLINE'
    for token in tokens:
        if token.kind == 'NEWLINE' and previous == 'NEWLINE':
            continue
        result.append(token.kind)
        result.append(token.kind == 'INDENT' ? '' : token.value)
        previous := token.kind
    let by_line = tokens_by_line(tokens)
    for index in 0..lines.len():
        let row = by_line.get(index + 1, [])
        let line = lines.get(index)
        let start = row.len() == 0 ? 0 : row.get(row.len() - 1).end_column - 1
        let comment = line.slice(start, line.len()).trim()
        if comment != '':
            result.append(comment)
    return result

export fn format_source(source: string, filename: string) -> Result[string, Error]:
    let original = source_lines(source)
    let _ = try parse_source(original, filename)
    let scanned = scan(original)
    let formatted = render_lines(original, scanned.tokens)
    let new_lines = source_lines(formatted)
    let new_scan = scan(new_lines)
    if new_scan.errors.len() != 0 or signature(original, scanned.tokens) != signature(new_lines, new_scan.tokens):
        return Err(CodegenError { message: ''.join(['Formatting ', filename, ' would change its tokens']) })
    return Ok(formatted)
