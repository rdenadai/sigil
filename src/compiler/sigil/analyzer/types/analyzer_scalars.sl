# Primitive operations shared by expression and binding analysis.

export const INT32_MIN: int64 = -2147483648
export const INT32_MAX: int64 = 2147483647

# A nominal refinement keeps its storage type in its internal name. Escape type grammar separators.
export fn refinement_name(storage: string, canonical: string) -> string:
    let encoded = storage.replace('%', '%25').replace('.', '%2E').replace('[', '%5B').replace(']', '%5D').replace(',', '%2C').replace(' ', '%20')
    return `.refined.{encoded}.{canonical}`

export fn refinement_storage(kind: string) -> string:
    if not kind.starts_with('.refined.'):
        return kind
    let storage = kind.split('.').get(2)
    if not storage.contains('%'):
        return storage
    return storage.replace('%20', ' ').replace('%2C', ',').replace('%5D', ']').replace('%5B', '[').replace('%2E', '.').replace('%25', '%')

export fn fits_int32(value: int64) -> bool:
    return value >= INT32_MIN and value <= INT32_MAX

export fn fits_integer(kind: string, value: int64) -> bool:
    if kind == 'int8':
        return value >= -128 and value <= 127
    if kind == 'byte':
        return value >= 0 and value <= 255
    return kind != 'int32' or fits_int32(value)

export fn integer_literal(text: string) -> Option[int64]:
    let clean = text.replace('_', '')
    let base: int64 = 10
    let digits = clean
    if clean.starts_with('0x') or clean.starts_with('0X'):
        base := 16
    else if clean.starts_with('0o') or clean.starts_with('0O'):
        base := 8
    else if clean.starts_with('0b') or clean.starts_with('0B'):
        base := 2
    if base != 10:
        digits := clean.slice(2, clean.len())
    if digits.len() == 0:
        return None
    let result: int64 = 0
    for scalar in digits:
        let point = int64(scalar)
        let digit: int64 = -1
        if point >= 48 and point <= 57:
            digit := point - 48
        else if point >= 65 and point <= 70:
            digit := point - 55
        else if point >= 97 and point <= 102:
            digit := point - 87
        if digit < 0 or digit >= base or result > (9223372036854775807 - digit) // base:
            return None
        result := result * base + digit
    return result

# Its magnitude has no positive int64 representation, but the signed literal is valid.
export fn minimum_integer_magnitude(text: string) -> bool:
    if text.len() < 18:
        return false
    let digits = text.replace('_', '').lower()
    let limit = '9223372036854775808'
    if digits.starts_with('0x'):
        digits := digits.slice(2, digits.len())
        limit := '8000000000000000'
    else if digits.starts_with('0o'):
        digits := digits.slice(2, digits.len())
        limit := '1000000000000000000000'
    else if digits.starts_with('0b'):
        digits := digits.slice(2, digits.len())
        limit := '1000000000000000000000000000000000000000000000000000000000000000'
    let start: int64 = 0
    loop start < digits.len() and digits.slice(start, start + 1) == '0':
        start += 1
    return digits.slice(start, digits.len()) == limit

export fn integer_type(kind: string) -> bool:
    return kind == 'byte' or kind == 'int8' or kind == 'int32' or kind == 'int64'

export fn floating_type(kind: string) -> bool:
    return kind == 'float32' or kind == 'float64'

export fn numeric_type(kind: string) -> bool:
    return integer_type(kind) or floating_type(kind) or kind == 'complex'

# A union with several numeric alternatives preserves each element's tag.
export fn multiple_numeric_members(members: list[string]) -> bool:
    let seen = false
    for member in members:
        if numeric_type(member):
            if seen:
                return true
            seen := true
    return false

# Common storage when no separate numeric tags are requested.
export fn numeric_list_member(kinds: list[string]) -> string:
    for kind in kinds:
        if not numeric_type(kind):
            return ''
    for candidate in ['complex', 'float64', 'float32', 'int64', 'int32', 'int8', 'byte']:
        if kinds.contains(candidate):
            return candidate
    return ''

export fn finite_decimal(text: string) -> bool:
    if text.len() > 16:
        return false
    for scalar in text:
        let point = int64(scalar)
        if point != 46 and (point < 48 or point > 57):
            return false
    return true

export fn plain_byte(text: string) -> bool:
    if text.len() != 1:
        return false
    for scalar in text:
        return int64(scalar) < 128
    return false

export fn type_name(kind: string) -> string:
    return match kind:
        'BYTE' => 'byte'
        'CHAR' => 'char'
        'INT8' => 'int8'
        'INT32' => 'int32'
        'INT64' => 'int64'
        'FLOAT32' => 'float32'
        'FLOAT64' => 'float64'
        'COMPLEX' => 'complex'
        'BOOL' => 'bool'
        'STRING' => 'string'
        'OBJECT' => 'object'
        _ => ''

export fn compatible(target: string, actual: string) -> bool:
    if target == actual:
        return true
    return match target:
        'int32' => actual == 'byte' or actual == 'int8'
        'int64' => integer_type(actual)
        'float32' => integer_type(actual) and actual != 'int64'
        'float64' => integer_type(actual) or actual == 'float32'
        'complex' => numeric_type(actual)
        _ => false

export fn castable(source: string, target: string) -> bool:
    if source == target:
        return true
    let real_source = integer_type(source) or floating_type(source)
    let real_target = integer_type(target) or floating_type(target)
    if real_source:
        return real_target or target in ['complex', 'string', 'bool'] or target == 'char' and integer_type(source)
    if source == 'string':
        return real_target or target in ['bool', 'char', 'complex']
    if source == 'bool':
        return real_target or target == 'string'
    if source == 'char':
        return target in ['byte', 'int32', 'int64', 'string']
    return source == 'complex' and target == 'string'

fn decimal_exponent(text: string) -> Option[int64]:
    let clean = text.replace('_', '').lower()
    let parts = clean.split('e')
    if parts.len() == 0 or parts.len() > 2:
        return None
    let power: int64 = 0
    if parts.len() == 2:
        let exponent = parts.get(1)
        let signed = exponent.starts_with('+') or exponent.starts_with('-')
        let digits = signed ? exponent.slice(1, exponent.len()) : exponent
        let size = integer_literal(digits) ?? 1000000
        power := size > 1000000 ? 1000000 : size
        if exponent.starts_with('-'):
            power := -power
    let decimal = parts.get(0).split('.')
    if decimal.len() > 2:
        return None
    let integer = decimal.get(0)
    let digits = ''.join(decimal)
    let leading: int64 = 0
    for ch in digits:
        if ch != c'0':
            break
        leading += 1
    if leading == digits.len():
        return 0
    return power + integer.len() - leading - 1

export fn fitting_decimal(text: string, kind: string) -> bool:
    let measured = decimal_exponent(text)
    if measured is None:
        return false
    let exponent = measured ?? 0
    let maximum: int64 = kind == 'float64' ? 308 : 38
    if exponent != maximum:
        return exponent < maximum
    # At the upper edge, compare the rounded value instead of truncating decimal digits.
    let parsed = float64.parse(text.replace('_', ''))
    return match parsed:
        Ok(value) => kind == 'float64' or float64(float32(value)) <= 3.4028234663852886e38
        Err(_) => false
export fn arithmetic_method(operator: string) -> string:
    return match operator:
        '+' => 'add'
        '-' => 'subtract'
        '*' => 'multiply'
        '/' => 'divide'
        _ => ''

# Non-decimal imaginary literals are unsigned integers converted directly
# to binary64. Keep the leading 53 bits plus the round and sticky bits so
# neither a large magnitude nor a long zero prefix requires a big integer.
export fn prefixed_component_bits(text: string) -> Option[int64]:
    let prefix = text.slice(0, 2).lower()
    let width: int64 = prefix == '0x' ? 4 : prefix == '0o' ? 3 : 1
    let length: int64 = 0
    let significand: int64 = 0
    let guard = false
    let sticky = false
    for scalar in text.slice(2, text.len()).lower():
        let code = int64(scalar)
        if code == 95:
            continue
        let digit = code >= 97 ? code - 87 : code - 48
        for offset in 0..width:
            let bit = (digit >> (width - offset - 1)) & 1
            if bit == 0 and length == 0:
                continue
            length += 1
            if length > 1024:
                return None
            if length <= 53:
                significand := significand * 2 + bit
            else if length == 54:
                guard := bit == 1
            else if bit == 1:
                sticky := true
    if length == 0:
        return 0
    if length < 53:
        significand := significand << int64(53 - length)
    if guard and (sticky or significand % 2 == 1):
        significand += 1
        if significand == 9007199254740992:
            if length == 1024:
                return None
            length += 1
            significand := 4503599627370496
    return ((length + 1022) << int64(52)) + (significand - 4503599627370496)
