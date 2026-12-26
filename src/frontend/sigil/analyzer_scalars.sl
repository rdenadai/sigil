# Primitive operations shared by expression and binding analysis.

export const INT32_MIN: int64 = -2147483648
export const INT32_MAX: int64 = 2147483647

export fn fits_int32(value: int64) -> bool:
    return value >= INT32_MIN and value <= INT32_MAX

export fn fits_integer(kind: string, value: int64) -> bool:
    if kind == 'int8':
        return value >= -128 and value <= 127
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

export fn integer_type(kind: string) -> bool:
    return kind == 'byte' or kind == 'int8' or kind == 'int32' or kind == 'int64'

export fn floating_type(kind: string) -> bool:
    return kind == 'float32' or kind == 'float64'

export fn numeric_type(kind: string) -> bool:
    return integer_type(kind) or floating_type(kind) or kind == 'complex'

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
        return real_target or target in ['complex', 'string', 'bool']
    if source == 'string':
        return real_target or target == 'bool' or target == 'char'
    if source == 'char':
        return target in ['byte', 'int32', 'int64', 'string']
    return source == 'bool' and target == 'string'

record DecimalMagnitude:
    exponent: int64
    significant: string

fn decimal_magnitude(text: string) -> Option[DecimalMagnitude]:
    let clean = text.replace('_', '').lower()
    let parts = clean.split('e')
    if parts.len() == 0 or parts.len() > 2:
        return None
    let power: int64 = 0
    if parts.len() == 2:
        let exponent = parts.get(1)
        let signed = exponent.starts_with('+') or exponent.starts_with('-')
        let digits = signed ? exponent.slice(1, exponent.len()) : exponent
        let number = integer_literal(digits)
        if number is None:
            return None
        let size = number ?? 0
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
        return DecimalMagnitude { exponent: 0, significant: '0' }
    return DecimalMagnitude { exponent: power + integer.len() - leading - 1,
                              significant: digits.slice(leading, digits.len()) }

export fn fitting_decimal(text: string, kind: string) -> bool:
    let number = decimal_magnitude(text)
    if number is not DecimalMagnitude:
        return false
    let maximum: int64 = kind == 'float64' ? 308 : 38
    if number.exponent != maximum:
        return number.exponent < maximum
    let digits = kind == 'float64' ? '17976931348623157' : '34028234'
    let significant = number.significant
    let prefix = significant.len() > digits.len() ? significant.slice(0, digits.len()) : significant
    return prefix <= digits
