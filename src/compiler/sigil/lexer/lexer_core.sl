import tables

export record Token:
    kind: string
    value: string
    line: int64
    column: int64
    end_column: int64

export record LexError:
    kind: string
    message: string
    line: int64
    column: int64

fn ascii_characters() -> list[string]:
    let characters: list[string] = []
    for scalar in '\u{0}\u{1}\u{2}\u{3}\u{4}\u{5}\u{6}\u{7}\u{8}\u{9}\u{a}\u{b}\u{c}\u{d}\u{e}\u{f}\u{10}\u{11}\u{12}\u{13}\u{14}\u{15}\u{16}\u{17}\u{18}\u{19}\u{1a}\u{1b}\u{1c}\u{1d}\u{1e}\u{1f}\u{20}\u{21}\u{22}\u{23}\u{24}\u{25}\u{26}\u{27}\u{28}\u{29}\u{2a}\u{2b}\u{2c}\u{2d}\u{2e}\u{2f}\u{30}\u{31}\u{32}\u{33}\u{34}\u{35}\u{36}\u{37}\u{38}\u{39}\u{3a}\u{3b}\u{3c}\u{3d}\u{3e}\u{3f}\u{40}\u{41}\u{42}\u{43}\u{44}\u{45}\u{46}\u{47}\u{48}\u{49}\u{4a}\u{4b}\u{4c}\u{4d}\u{4e}\u{4f}\u{50}\u{51}\u{52}\u{53}\u{54}\u{55}\u{56}\u{57}\u{58}\u{59}\u{5a}\u{5b}\u{5c}\u{5d}\u{5e}\u{5f}\u{60}\u{61}\u{62}\u{63}\u{64}\u{65}\u{66}\u{67}\u{68}\u{69}\u{6a}\u{6b}\u{6c}\u{6d}\u{6e}\u{6f}\u{70}\u{71}\u{72}\u{73}\u{74}\u{75}\u{76}\u{77}\u{78}\u{79}\u{7a}\u{7b}\u{7c}\u{7d}\u{7e}\u{7f}':
        characters.append(`{scalar}`)
    return characters

class SourceLine:
    characters: list[string]
    ascii_source: string
    pub length: int64

    fn new(characters: list[string], length: int64, ascii_source: string) -> SourceLine:
        self.characters = characters
        self.length = length
        self.ascii_source = ascii_source
        return self

    pub fn at(self, index: int64) -> string:
        if index >= self.length:
            return ''
        return self.characters.get(index)

    pub fn slice(self, start: int64, stop: int64) -> string:
        if stop == start + 1:
            return self.at(start)
        if self.ascii_source != '':
            return self.ascii_source.slice(start, stop)
        let parts: list[string] = []
        for index in start..stop:
            parts.append(self.characters.get(index))
        return ''.join(parts)

    pub fn prefix(self, stop: int64) -> SourceLine:
        # Share the scalar index so interpolation does not copy the line or
        # scan beyond its closing brace. Positions stay relative to the line.
        return SourceLine(self.characters, stop, self.ascii_source)

fn index_line(source: string, ascii: list[string]) -> SourceLine:
    let characters: list[string] = []
    let ascii_only = true
    for scalar in source:
        let point = int64(scalar)
        if point < 128:
            characters.append(ascii.get(point))
        else:
            ascii_only := false
            characters.append(`{scalar}`)
    return SourceLine(characters, characters.len(), ascii_only ? source : '')


fn digit(ch: string) -> bool:
    return '0' <= ch and ch <= '9'

fn in_ranges(ch: string, boundaries: string) -> bool:
    let lower: int64 = 0
    let upper = boundaries.len()
    loop lower < upper:
        let middle = lower + (upper - lower) // 2
        if ch < boundaries.slice(middle, middle + 1):
            upper := middle
        else:
            lower := middle + 1
    return lower % 2 == 1

fn alpha(ch: string) -> bool:
    if ch > '\u{7f}':
        return in_ranges(ch, tables.unicode_letters())
    return ('a' <= ch and ch <= 'z') or ('A' <= ch and ch <= 'Z')

export fn valid_numeric_suffix(text: string) -> bool:
    if not alpha(text.slice(0, 1)):
        return false
    for scalar in text:
        let character = `{scalar}`
        if not (alpha(character) or digit(character) or character == '_'):
            return false
    return true

fn any_digit(ch: string) -> bool:
    if ch > '\u{7f}':
        return in_ranges(ch, tables.unicode_digits())
    return digit(ch)

fn alphanumeric(ch: string) -> bool:
    if ch > '\u{7f}':
        return in_ranges(ch, tables.unicode_alphanumerics())
    return alpha(ch) or digit(ch)

fn identifier(ch: string) -> bool:
    return ('a' <= ch and ch <= 'z') or ch == '_' or digit(ch) or ('A' <= ch and ch <= 'Z') or ch > '\u{7f}'

fn numeric_tail(text: SourceLine, start: int64) -> int64:
    let index = start
    loop alphanumeric(text.at(index)) or text.at(index) == '_':
        index += 1
    return index

fn whitespace(ch: string) -> bool:
    if ch == ' ':
        return true
    if ch > ' ':
        return ch > '\u{7f}' and ch.trim() == ''
    return ('\t' <= ch and ch <= '\r') or ('\u{1c}' <= ch and ch <= '\u{1f}')

fn add(tokens: list[Token], kind: string, value: string, row: int64, start: int64, stop: int64) -> None:
    tokens.append(Token { kind: kind, value: value, line: row, column: start + 1, end_column: stop + 1 })

fn fail(errors: list[LexError], message: string, row: int64, start: int64, kind: string = 'SyntaxError') -> None:
    errors.append(LexError { kind: kind, message: message, line: row, column: start + 1 })

fn digits_end(text: SourceLine, start: int64, alphabet: string) -> int64:
    let index = start
    loop index < text.length:
        let ch = text.at(index)
        if alphabet.contains(ch):
            index += 1
        else if ch == '_' and index > start and index + 1 < text.length and alphabet.contains(text.at(index + 1)):
            index += 1
        else:
            break
    return index

fn ident_end(text: SourceLine, start: int64) -> int64:
    let index = start
    loop identifier(text.at(index)):
        index += 1
    return index

fn number(text: SourceLine, start: int64, row: int64, tokens: list[Token], errors: list[LexError]) -> int64:
    let index = start
    let kind = 'INTEGER'
    let alphabet = '0123456789'
    let marker = text.at(start) == '0' ? text.at(start + 1).lower() : ''
    if marker == 'x' or marker == 'o' or marker == 'b':
        alphabet := marker == 'x' ? '0123456789abcdefABCDEF' : (marker == 'o' ? '01234567' : '01')
        index := digits_end(text, start + 2, alphabet)
        if index == start + 2 or any_digit(text.at(index)):
            let stop = index == start + 2 ? numeric_tail(text, index) : digits_end(text, index, '0123456789')
            let bad = text.slice(start, stop)
            fail(errors, `Invalid numeric literal: '{bad}'`, row, start)
            return text.length
    else:
        index := digits_end(text, start, alphabet)
        if text.at(index) == '.' and text.at(index + 1) != '.':
            kind := 'FLOAT'
            index := digits_end(text, index + 1, alphabet)
        if text.at(index) == 'e' or text.at(index) == 'E':
            let exponent = index + 1
            if text.at(exponent) == '+' or text.at(exponent) == '-':
                exponent += 1
            if any_digit(text.at(exponent)):
                kind := 'FLOAT'
                index := digits_end(text, exponent, alphabet)
                if index == exponent:
                    let bad = text.slice(start, index)
                    fail(errors, `Invalid numeric literal: '{bad}'`, row, start)
                    return text.length
            else if exponent > index + 1 or (exponent < text.length and not alpha(text.at(exponent))):
                let tail = numeric_tail(text, index)
                let stop = tail > exponent ? tail : exponent
                let bad = text.slice(start, stop)
                fail(errors, `Invalid numeric literal: '{bad}'`, row, start)
                return text.length
    if text.at(index) == '_':
        let bad = text.slice(start, numeric_tail(text, index))
        fail(errors, `Invalid numeric literal: '{bad}'`, row, start)
        return text.length
    if text.at(index) > '\u{7f}' and not alpha(text.at(index)):
        fail(errors, 'Invalid numeric suffix', row, index)
        return text.length
    if alpha(text.at(index)):
        let stop = numeric_tail(text, index)
        if text.at(stop) > '\u{7f}' and not alphanumeric(text.at(stop)):
            fail(errors, 'Invalid numeric suffix', row, stop)
            return text.length
        let offset = index + 1
        loop offset < stop:
            let ch = text.at(offset)
            if not (alpha(ch) or digit(ch) or ch == '_'):
                let suffix = text.slice(index, stop)
                fail(errors, `Invalid numeric suffix: '{suffix}'`, row, index)
                return text.length
            offset += 1
        kind := text.slice(index, stop) == 'i' ? 'COMPLEX' : 'CUSTOM_NUMERIC'
        index := stop
    add(tokens, kind, text.slice(start, index), row, start, index)
    return index

fn scan_literal(text: SourceLine, start: int64, row: int64, tokens: list[Token], errors: list[LexError]) -> int64:
    let head = text.at(start)
    let raw = head == 'r'
    let label = head == 'b' ? 'byte' : (head == 'c' ? 'char' : 'string')
    let first = start + int64(head == '\'' ? 1 : 2)
    let delimiter = text.at(first - 1)
    let end = first
    loop end < text.length:
        let ch = text.at(end)
        if ch == delimiter:
            let value = text.slice(first, end)
            if raw:
                value := value.replace('\\', '\\\\').replace('\'', '\\\'')
            if label == 'char' and value == '':
                fail(errors, 'Empty char literal', row, start)
                return text.length
            add(tokens, label.upper(), value, row, start, end + 1)
            return end + 1
        end += int64((not raw and ch == '\\' and end + 1 < text.length) ? 2 : 1)
    fail(errors, `Unterminated {label} literal`, row, start)
    return text.length

class Header:
    indent: int64 = 0
    questions: int64 = 0

    fn new(indent: int64) -> Header:
        self.indent := indent
        return self

class Context:
    bracket: bool = false
    levels: list[int64] = [0]
    headers: list[Header] = []

    fn new(bracket: bool = false, initial_indent: int64 = 0) -> Context:
        self.bracket := bracket
        self.levels := [initial_indent]
        return self

export class Scanner:
    pub tokens: list[Token] = []
    pub errors: list[LexError] = []
    words: map[string, string] = tables.words()
    reserved_lower: map[string, string] = tables.reserved_lower()
    special: map[string, string] = tables.special()
    operators: map[string, string] = tables.operators()
    operator_widths: map[string, int64] = tables.operator_widths()
    statements: map[string, string] = tables.statements()
    frames: list[Context] = [Context()]
    ascii: list[string] = ascii_characters()
    indentation: int64 = 0
    pending_count: int64 = -1
    pending_indent: int64 = 0
    has_value: bool = false
    value_blocks: set[tuple[int64, int64]] = {}

    fn frame(self) -> Context:
        return self.frames.get(self.frames.len() - 1)

    fn drop_brackets(self) -> None:
        loop self.frame().bracket:
            let _ = self.frames.pop()
        let last = self.tokens.get(self.tokens.len() - 1)
        add(self.tokens, 'NEWLINE', '\n', last.line, last.end_column - 1, last.end_column)

    fn block_expression(self) -> None:
        let current = self.frame()
        if current.bracket:
            current.headers.append(Header(indent=self.indentation))
        else:
            self.has_value := false
            if self.tokens.len() > 1:
                let previous = self.tokens.get(self.tokens.len() - 2).kind
                self.has_value := previous != 'NEWLINE' and previous != 'INDENT' and previous != 'DEDENT'

    fn before_operator(self, op: string, line: int64, index: int64) -> None:
        if op == '(' or op == '[' or op == '{':
            self.frames.append(Context(bracket=true))
        else if op == ')' or op == ']' or op == '}':
            loop self.frames.len() > 1:
                let closed = self.frames.pop() ?? Context()
                if closed.bracket:
                    break
                add(self.tokens, 'NEWLINE', '\n', line, index, index)
                for _ in 1..closed.levels.len():
                    add(self.tokens, 'DEDENT', '', line, index, index)
        else if op == ':' or op == '?':
            let current = self.frame()
            if not current.bracket or current.headers.len() == 0:
                return
            let head = current.headers.get(current.headers.len() - 1)
            if op == '?':
                head.questions += 1
            else if head.questions > 0:
                head.questions -= 1
            else:
                self.pending_count := self.tokens.len() + 1
                self.pending_indent := head.indent
                let _ = current.headers.pop()

    fn start_line(self, row: int64, index: int64, first: string, word: string, text: SourceLine) -> bool:
        loop:
            let current = self.frame()
            if current.bracket:
                if first != '@' and self.statements.get(self.words.get(word, ''), '') == '':
                    return true
                self.drop_brackets()
                continue
            let nested = self.frames.len() > 1
            if nested and (first == ')' or first == ']' or first == '}'):
                return true
            let has_value = self.has_value
            self.has_value := false
            let levels = current.levels
            if index > levels.get(levels.len() - 1):
                levels.append(index)
                add(self.tokens, 'INDENT', text.slice(0, index), row, 0, index)
                if has_value:
                    self.value_blocks.add((self.frames.len(), index))
            loop levels.len() > 1 and index < levels.get(levels.len() - 1):
                let popped = levels.pop() ?? 0
                add(self.tokens, 'DEDENT', '', row, 0, 0)
                if self.value_blocks.remove((self.frames.len(), popped)):
                    if first != ':' and index >= levels.get(levels.len() - 1) and not (nested and levels.len() == 1):
                        add(self.tokens, 'NEWLINE', '\n', row, 0, 0)
            if nested and levels.len() == 1:
                let _ = self.frames.pop()
                continue
            return index == levels.get(levels.len() - 1)

    fn end_line(self, row: int64, size: int64) -> None:
        if self.frame().bracket:
            if self.pending_count != self.tokens.len():
                return
            self.frames.append(Context(initial_indent=self.pending_indent))
        add(self.tokens, 'NEWLINE', '\n', row, size, size + 1)

    pub fn scan_line(self, source: string, row: int64) -> None:
        let index: int64 = 0
        let tab = source.find('\t')
        if tab is not None:
            fail(self.errors, 'Tabs are not allowed.', row, tab ?? 0, 'IndentationError')
        let text = index_line(source, self.ascii)
        let size = text.length
        loop text.at(index) == ' ':
            index += 1
        if index < size and text.at(index) != '#':
            self.indentation := index
            let first = text.at(index)
            let word = ''
            if self.frame().bracket:
                # The reference tests a Unicode word here, which is narrower
                # than the language's full identifier alphabet.
                word := text.slice(index, numeric_tail(text, index))
                if word != '':
                    first := ''
            if not self.start_line(row, index, first, word, text):
                fail(self.errors, 'Unindent does not match any outer indentation level.', row, index, 'IndentationError')
            self.scan_content(text, row, index, size)
        self.end_line(row, size)

    fn scan_content(self, text: SourceLine, row: int64, first: int64, size: int64) -> None:
        let index = first
        loop index < size:
            let ch = text.at(index)
            if ch == '#':
                break
            if whitespace(ch):
                index += 1
                continue
            let next = (ch == '.' or ch == 'b' or ch == 'c' or ch == 'r') ? text.at(index + 1) : ''
            if ch == '.' and not any_digit(next):
                let end = index + 1
                loop text.at(end) == '.':
                    end += 1
                let count = end - index
                if count > 3:
                    let dots = text.slice(index, end)
                    fail(self.errors, `Invalid dot sequence '{dots}'`, row, index)
                    break
                if count == 2 and text.at(end) == '<':
                    fail(self.errors, '\'..<\' is not supported; use \'..\' or \'..=\'', row, index)
                    break
                if count == 2 and text.at(end) == '=':
                    end += 1
                if count == 1:
                    let following = end
                    loop whitespace(text.at(following)):
                        following += 1
                    let member = text.at(following)
                    let named = alpha(member) or member == '_' or (self.frame().bracket and (member == '' or member == '#'))
                    if not named:
                        fail(self.errors, 'Expected member name after \'.\'', row, index)
                        break
                let op = text.slice(index, end)
                add(self.tokens, self.operators.get(op, ''), op, row, index, end)
                index := end
                continue
            if ch == '\'' or ((ch == 'b' or ch == 'c' or ch == 'r') and next == '\'') or (ch == 'r' and next == '"'):
                index := scan_literal(text, index, row, self.tokens, self.errors)
                continue
            if digit(ch) or (ch == '.' and digit(next)):
                index := number(text, index, row, self.tokens, self.errors)
                continue
            if ch == '`':
                index := self.template(text, row, index, size)
                continue
            let alias = ch > '\u{7f}' ? self.special.get(ch, '') : ''
            if alias != '':
                add(self.tokens, alias, ch, row, index, index + 1)
                index += 1
                continue
            if identifier(ch):
                let stop = ident_end(text, index)
                let word = text.slice(index, stop)
                let kind = self.words.get(word, 'IDENTIFIER')
                if any_digit(ch):
                    fail(self.errors, `Invalid identifier starting with a digit: '{word}'`, row, index)
                if kind == 'IDENTIFIER' and word != 'Match':
                    let spelling = self.reserved_lower.get(word.lower(), '')
                    if spelling != '':
                        fail(self.errors, `Invalid casing for reserved word '{word}': write '{spelling}', or choose another name`, row, index)
                let block = false
                if kind == 'MATCH' or kind == 'HANDLE':
                    let previous = self.tokens.len() == 0 ? '' : self.tokens.get(self.tokens.len() - 1).kind
                    block := previous != '.' and previous != '?.' and previous != 'FUNCTION'
                add(self.tokens, kind, word, row, index, stop)
                if block:
                    self.block_expression()
                index := stop
                continue
            let width = self.operator_widths.get(ch, 1)
            let matched = false
            loop width > 0:
                if width <= size - index:
                    let op = width == 1 ? ch : text.slice(index, index + width)
                    let kind = self.operators.get(op, '')
                    if kind != '' and not (op == '?.' and any_digit(text.at(index + 2))):
                        self.before_operator(op, row, index)
                        add(self.tokens, kind, op, row, index, index + width)
                        index += width
                        matched := true
                        break
                width -= 1
            if not matched:
                fail(self.errors, `Unknown character: '{ch}'`, row, index)
                index += 1

    fn template(self, text: SourceLine, row: int64, first: int64, size: int64) -> int64:
        let start = first + 1
        let cursor = start
        let brace: int64 = -1
        let body_has_content = false
        loop cursor < size:
            let ch = text.at(cursor)
            let next = text.at(cursor + 1)
            if ch == '\\' and (next == '{' or next == '}'):
                if brace >= 0:
                    fail(self.errors, 'Escape not allowed inside interpolation body', row, cursor)
                    return size
                cursor += 2
                continue
            if ch == '\\' and next == '\\' and brace < 0:
                cursor += 2
                continue
            # The brace of `\u{41}` is part of the escape and opens no interpolation.
            if ch == '\\' and next == 'u' and text.at(cursor + 2) == '{' and brace < 0:
                cursor += 3
                continue
            if ch == '`':
                if brace >= 0:
                    fail(self.errors, 'Backtick not allowed inside interpolation body', row, cursor)
                    return size
                break
            if ch == '{':
                if brace >= 0:
                    fail(self.errors, 'Nested braces in interpolation', row, cursor)
                    return size
                brace := cursor
                body_has_content := false
            else if ch == '}' and brace >= 0:
                if not body_has_content:
                    fail(self.errors, 'Empty interpolation body', row, brace)
                    return size
                brace := -1
            else if brace >= 0 and not whitespace(ch):
                body_has_content := true
            cursor += 1
        if cursor == size:
            fail(self.errors, 'Unterminated string interpolation', row, first)
            return size
        add(self.tokens, '`', '`', row, first, first + 1)
        add(self.tokens, 'STRING_TEMPLATE', text.slice(start, cursor), row, start, cursor)
        let outer = self.frames
        self.frames := [Context()]
        let raw: list[string] = []
        let origin = start
        let pos = start
        let segmented = false
        loop pos < cursor:
            let ch = text.at(pos)
            let next = text.at(pos + 1)
            if ch == '\\' and (next == '{' or next == '}' or next == '\\'):
                raw.append(next == '\\' ? '\\\\' : next)
                pos += 2
                continue
            if ch == '\\' and next == 'u' and text.at(pos + 2) == '{':
                raw.append('\\u{')
                pos += 3
                continue
            if ch == '{':
                if raw.len() != 0 or segmented:
                    let value = ''.join(raw)
                    add(self.tokens, 'TEMPLATE_TEXT', value, row, origin, origin + value.len())
                raw := []
                let stop = pos + 1
                loop text.at(stop) != '}':
                    stop += 1
                self.scan_content(text.prefix(stop), row, pos + 1, stop)
                pos := stop + 1
                origin := pos
                segmented := true
                continue
            raw.append(ch)
            pos += 1
        if raw.len() != 0 or not segmented:
            let value = ''.join(raw)
            add(self.tokens, 'TEMPLATE_TEXT', value, row, origin, origin + value.len())
        self.frames := outer
        add(self.tokens, '`', '`', row, cursor, cursor + 1)
        return cursor + 1

    pub fn finish(self, row: int64) -> None:
        loop self.frames.len() > 0:
            if self.frame().bracket:
                self.drop_brackets()
                continue
            let ended = self.frames.pop() ?? Context()
            for _ in 1..ended.levels.len():
                add(self.tokens, 'DEDENT', '', row, 0, 0)
        add(self.tokens, 'EOF', '', row, 0, 0)

export fn source_lines(text: string) -> list[string]:
    let normalized = text.replace('\r\n', '\n').replace('\r', '\n')
    for separator in ['\u{b}', '\u{c}', '\u{1c}', '\u{1d}', '\u{1e}', '\u{85}', '\u{2028}', '\u{2029}']:
        if normalized.contains(separator):
            normalized := normalized.replace(separator, '\n')
    return normalized.lines()

export fn scan(lines: list[string]) -> Scanner:
    let scanner = Scanner()
    let row: int64 = 0
    for line in lines:
        row += 1
        scanner.scan_line(line, row)
    scanner.finish(row)
    return scanner
