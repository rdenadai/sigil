from analyzer_scalars import integer_literal, plain_byte

const HEX = '0123456789abcdefABCDEF'
const STRING_ESCAPES = ['\\', '\'', 'n', 'r', 't', '0']

fn digits_in(part: string, alphabet: string) -> bool:
    if part == '':
        return false
    for digit in part:
        if not alphabet.contains(string(digit)):
            return false
    return true

fn unicode_scalar(digits: string) -> bool:
    let candidate = integer_literal(`0x{digits}`)
    if candidate is not int64:
        return false
    return candidate <= 1114111 and (candidate < 55296 or candidate > 57343)

# A template and a char also take `\"`, which a quoted string does not.
export fn string_escape_problem(raw: string, double_quote: bool = false) -> string:
    if not raw.contains('\\'):
        return ''
    let characters: list[string] = []
    for character in raw:
        characters.append(string(character))
    let index: int64 = 0
    loop index < characters.len():
        if characters.get(index) != '\\':
            index += 1
            continue
        index += 1
        if index == characters.len():
            return 'unterminated escape'
        let escape = characters.get(index)
        if STRING_ESCAPES.contains(escape) or double_quote and escape == '"':
            index += 1
            continue
        if escape == 'u' and index + 1 < characters.len() and characters.get(index + 1) == '{':
            index += 2
            let digits: list[string] = []
            loop index < characters.len() and characters.get(index) != '}' and digits.len() < 7:
                digits.append(characters.get(index))
                index += 1
            let text = ''.join(digits)
            if index == characters.len() or characters.get(index) != '}' or digits.len() > 6 or not digits_in(text, HEX):
                return 'invalid Unicode escape'
            if not unicode_scalar(text):
                return 'invalid Unicode scalar'
            index += 1
            continue
        let hint = escape in ['x', 'u', 'U'] ? '; write the character as \\u{HEX}' : ''
        return `unsupported escape \\{escape}{hint}`
    return ''

export fn single_string_scalar(raw: string) -> bool:
    if not raw.starts_with('\\'):
        return raw.len() == 1
    if raw.len() == 2:
        return STRING_ESCAPES.contains(raw.slice(1, 2))
    if raw.starts_with('\\u{') and raw.ends_with('}'):
        let digits = raw.slice(3, raw.len() - 1)
        return digits.len() <= 6 and digits_in(digits, HEX) and unicode_scalar(digits)
    return false

export fn byte_literal_value(raw: string) -> Option[int64]:
    if not raw.starts_with('\\'):
        return plain_byte(raw) ? int64(char(raw)) : None
    let escape = raw.slice(1, raw.len())
    if escape.len() == 3 and escape.starts_with('x') and digits_in(escape.slice(1, 3), HEX):
        return integer_literal(`0{escape}`)
    if escape.len() <= 3 and digits_in(escape, '01234567'):
        let value = integer_literal(`0o{escape}`)
        return value is int64 ? value & 255 : None
    return match escape:
        '\\' => 92
        '\'' => 39
        '"' => 34
        'a' => 7
        'b' => 8
        'f' => 12
        'n' => 10
        'r' => 13
        't' => 9
        'v' => 11
        _ => None

# A char takes the escapes of a string, the ones that code generation decodes.
export fn char_escape_problem(raw: string) -> string:
    let problem = string_escape_problem(raw, double_quote=true)
    if problem != '':
        return `char literal has an {problem}`
    if raw == '\\"' or single_string_scalar(raw):
        return ''
    return 'char literal must decode to exactly one character'
