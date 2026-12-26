import std.formats.encoding as encoding
from codegen_errors import CodegenError

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

const DIGITS = '0123456789ABCDEF'

# LLVM writes both float constants and double constants using the double bit pattern.
export fn float_constant(spelling: string, single_precision: bool) -> Result[string, CodegenError]:
    let text = spelling.replace('_', '')
    let value = single_precision ? float64(float32(text)) : float64(text)
    unsafe:
        let memory = calloc(1, 8)
        if memory.is_null():
            return Err(CodegenError { message: 'Native codegen ran out of memory while encoding a float literal' })
        ptr[float64](memory).write(value)
        let bits = ptr[int64](memory).read()
        free(memory)
    let digits = ['0x']
    let shift: int64 = 60
    loop shift >= 0:
        let digit = (bits >> shift) & 15
        digits.append(DIGITS.slice(digit, digit + 1))
        shift -= 4
    return Ok(''.join(digits))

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
