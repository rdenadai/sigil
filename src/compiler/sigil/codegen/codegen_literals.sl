import std.formats.encoding as encoding
from codegen_errors import CodegenError

# LLVM decimal constants need a decimal point even when a source literal has an exponent.
export fn float_constant(spelling: string) -> string:
    let text = spelling.replace('_', '').lower()
    if text.contains('.'):
        return text
    let exponent = text.find('e') ?? -1
    return exponent < 0 ? `{text}.0` : `{text.slice(0, exponent)}.0{text.slice(exponent, text.len())}`

fn escape_character(value: char) -> Option[char]:
    return match value:
        c'\\' => c'\\'
        c'\'' => c'\''
        c'"' => c'"'
        c'n' => c'\n'
        c'r' => c'\r'
        c't' => c'\t'
        c'0' => c'\0'
        _ => None

fn scalar_text(scalar: int32) -> string:
    let bytes: list[byte] = []
    if scalar < 128:
        bytes := [byte(scalar)]
    else if scalar < 2048:
        bytes := [byte(192 | (scalar >> 6)), byte(128 | (scalar & 63))]
    else if scalar < 65536:
        bytes := [byte(224 | (scalar >> 12)), byte(128 | ((scalar >> 6) & 63)), byte(128 | (scalar & 63))]
    else:
        bytes := [byte(240 | (scalar >> 18)), byte(128 | ((scalar >> 12) & 63)),
                  byte(128 | ((scalar >> 6) & 63)), byte(128 | (scalar & 63))]
    return encoding.from_utf8_lossy(bytes)

export fn decode_text(value: string) -> Result[string, CodegenError]:
    if not value.contains('\\'):
        return Ok(value)
    let parts: list[char] = []
    for digit in value:
        parts.append(digit)
    let text: list[string] = []
    let index: int64 = 0
    loop index < parts.len():
        let current = parts.get(index)
        index += 1
        if current != c'\\':
            text.append(string(current))
            continue
        if index == parts.len():
            return Err(CodegenError { message: 'Incomplete escape in a native codegen text literal' })
        let escape = parts.get(index)
        index += 1
        if escape == c'u' and index < parts.len() and parts.get(index) == c'{':
            index += 1
            let scalar: int32 = 0
            loop index < parts.len() and parts.get(index) != c'}':
                let digit = int32(parts.get(index))
                let number = digit <= 57 ? digit - 48 : (digit | 32) - 87
                if number < 0 or number > 15:
                    return Err(CodegenError { message: 'Invalid Unicode escape in a native codegen text literal' })
                scalar := scalar * 16 + number
                index += 1
            if index == parts.len():
                return Err(CodegenError { message: 'Incomplete Unicode escape in a native codegen text literal' })
            text.append(scalar_text(scalar))
            index += 1
        else:
            let character = escape_character(escape)
            if character is not char:
                return Err(CodegenError { message: 'Unsupported escape in a native codegen text literal' })
            text.append(string(character))
    return Ok(''.join(text))
