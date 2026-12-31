from lexer_core import Token, scan

const BACKTICK = '`'
const BINARY = ['!=', '%', '%=', '&', '&=', '**=', '*=', '+=', '-=', '->', '/', '//', '//=', '/=', ':=', '<', '<<', '<<=', '<=', '==', '=>', '>', '>=', '>>', '>>=', '?', '??', '^', '^=', '|', '|=', '|>']
const CONTEXTUAL = ['*', '**', '+', '-']
const PREFIX = ['!', '~']
const OPERAND_END = [')', 'BOOLEAN', 'BYTE', 'CHAR', 'COMPLEX', 'CUSTOM_NUMERIC', 'FLOAT', 'IDENTIFIER', 'INTEGER', 'NONE', 'SELF', 'SELF_TYPE', 'STRING', 'STRING_TEMPLATE', 'SUPER', ']', '_', '}']
const CALLEE_END = [')', 'ARRAY', 'BOOL', 'BYTE', 'CALLABLE', 'CHAR', 'COMPLEX', 'ELLIPSIS', 'FLOAT32', 'FLOAT64', 'IDENTIFIER', 'INT32', 'INT64', 'INT8', 'LIST', 'MAIN', 'MAP', 'NONE', 'OBJECT', 'SELF', 'SELF_TYPE', 'SET', 'STRING', 'SUPER', 'TUPLE', ']']
const OPENERS = ['(', '[', '{']
const CLOSERS = [')', ']', '}']
const AFTER_CLAUSE = ['(', '-']
const NO_SPACE_BEFORE = [')', ',', '.', '?.', ']']
const NO_SPACE_AFTER = ['(', '.', '?.', '[']
const KEYWORDS = ['ABORT', 'ABSTRACT', 'AFFINE', 'ALL', 'ALLOC', 'AND', 'ANY', 'AS', 'ASSERT', 'ASYNC', 'AWAIT', 'BREAK', 'CASE', 'CATCH', 'CLASS', 'COMPTIME', 'CONST', 'CONTINUE', 'DEFER', 'EFFECT', 'ELSE', 'ENUM', 'ERRDEFER', 'EXPORT', 'FINALLY', 'FOR', 'FROM', 'FUNCTION', 'GLOBAL', 'GOTO', 'HANDLE', 'IF', 'IMPL', 'IMPLEMENTS', 'IMPORT', 'IN', 'IS', 'LAMBDA', 'LAZY', 'LET', 'LINEAR', 'LITERAL', 'LIVE', 'LOCAL', 'LOOP', 'MACRO', 'MAIN', 'MATCH', 'MIGRATE', 'MODULE', 'NOT', 'OR', 'OVERRIDE', 'PERFORM', 'PROTOCOL', 'PUB', 'QUOTE', 'RAISE', 'RECORD', 'REGION', 'RELOADABLE', 'RESUME', 'RETURN', 'SELF', 'SELF_TYPE', 'STATIC', 'STRUCT', 'SUPER', 'THROW', 'TO_HEAP', 'TO_REGION', 'TRY', 'TYPE', 'UNION', 'UNTIL', 'USING', 'VAR', 'WITH', 'YIELD']
const BEFORE_METHOD = ['.', '?.', 'FUNCTION']

export record FormatUnit:
    text: string
    kind: string
    spaced: bool

export fn layout_token(token: Token) -> bool:
    return token.kind in ['INDENT', 'DEDENT', 'NEWLINE', 'EOF']

fn contextual(kind: string) -> bool:
    return kind in CONTEXTUAL

fn operand(kind: string) -> bool:
    return kind in OPERAND_END or kind in [BACKTICK, 'TEMPLATE_TEXT']

fn line_units(line: string, tokens: list[Token]) -> list[FormatUnit]:
    let units: list[FormatUnit] = []
    let end: int64 = -1
    let index: int64 = 0
    loop index < tokens.len():
        let token = tokens.get(index)
        let start = token.column - 1
        let stop = token.end_column - 1
        let kind = token.kind
        if kind == BACKTICK and index + 1 < tokens.len():
            let body = tokens.get(index + 1)
            let closing_column = start + body.value.len() + 2
            let closing = index + 1
            loop closing < tokens.len():
                let candidate = tokens.get(closing)
                if candidate.kind == BACKTICK and candidate.column == closing_column:
                    break
                closing += 1
            if closing < tokens.len():
                index := closing
                stop := closing_column
                kind := 'TEMPLATE_TEXT'
        else if index > 0 and kind in KEYWORDS and tokens.get(index - 1).kind in BEFORE_METHOD:
            kind := 'IDENTIFIER'
        units.append(FormatUnit { text: line.slice(start, stop), kind: kind, spaced: end >= 0 and start > end })
        end := stop
        index += 1
    return units

fn clause_index(units: list[FormatUnit]) -> int64:
    if units.len() == 0:
        return -1
    if units.get(0).text in ['requires', 'ensures', 'invariant', 'decreases']:
        return 0
    if units.get(0).kind != 'TYPE' and (units.len() < 2 or units.get(1).kind != 'TYPE'):
        return -1
    for index in 0..units.len():
        if units.get(index).text == 'where':
            return index
    return -1

fn gap(left: FormatUnit, left_binary: bool, right: FormatUnit, right_binary: bool) -> string:
    if right.kind in NO_SPACE_BEFORE or (right.kind == ':' and not right_binary) or left.kind in NO_SPACE_AFTER:
        return ''
    if left.kind in [',', ':'] or left_binary or right_binary:
        return ' '
    if left.kind in PREFIX or contextual(left.kind):
        return ''
    if right.kind in ['(', '['] and left.kind in CALLEE_END:
        return ''
    return right.spaced ? ' ' : ''

fn join_units(units: list[FormatUnit], depth: int64, previous_kind: string) -> string:
    let parts: list[string] = []
    let ternaries: map[int64, int64] = {}
    let brackets = depth
    let before = previous_kind
    let previous_binary = false
    let clause = previous_kind == '' ? clause_index(units) : -1
    for index in 0..units.len():
        let unit = units.get(index)
        let kind = unit.kind
        let binary = kind in BINARY or (kind == '=' and brackets == 0)
        if contextual(kind):
            binary := operand(before)
        let starts_clause = clause >= 0 and index == clause + 1 and unit.spaced and kind in AFTER_CLAUSE
        if kind == '?':
            ternaries.set(brackets, ternaries.get(brackets, 0) + 1)
        else if kind == ':' and ternaries.get(brackets, 0) > 0:
            ternaries.set(brackets, ternaries.get(brackets, 0) - 1)
            binary := true
        if starts_clause:
            parts.append(' ')
            binary := false
        else if index > 0:
            parts.append(gap(units.get(index - 1), previous_binary, unit, binary))
        parts.append(unit.text)
        if kind in OPENERS:
            brackets += 1
        else if kind in CLOSERS and brackets > 0:
            brackets -= 1
        before := kind
        previous_binary := binary
    return ''.join(parts)

fn significant(tokens: list[Token]) -> list[string]:
    let result: list[string] = []
    for token in tokens:
        if not layout_token(token):
            result.append(token.kind)
            result.append(token.value)
    return result

export fn format_code(line: string, tokens: list[Token], depth: int64, previous_kind: string) -> string:
    let start = tokens.get(0).column - 1
    let end = tokens.get(tokens.len() - 1).end_column - 1
    let code = join_units(line_units(line, tokens), depth, previous_kind)
    let relexed = scan([code])
    if relexed.errors.len() != 0 or significant(relexed.tokens) != significant(tokens):
        code := line.slice(start, end)
    let comment = line.slice(end, line.len()).trim()
    return comment == '' ? code : ''.join([code, '  ', comment])
