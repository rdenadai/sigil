import std.numbers.math as math
from std.formats.regex import Match, Regex
from source_text import scalar_text
from analyzer_scalars import fits_integer, floating_type, integer_type

const LOW = int64.lowest()
const HIGH = int64.highest()

export class ConstantValue:
    pub kind: string
    pub number: int64
    pub real: float64
    pub text: string
    pub items: list[ConstantValue]
    pub fields: list[string]
    pub variant: string
    pub frozen: bool
    pub closure_index: int64 = -1
    pub proven_refinement: string = ''
    pub revision: int64 = 0
    pub regex_program: Option[Regex] = None
    pub regex_match: Option[Match] = None

    fn new(kind: string, number: int64 = 0, real: float64 = 0.0, text: string = '', items: list[ConstantValue] = [],
           fields: list[string] = [], variant: string = '', frozen: bool = false):
        self.kind = kind
        self.number = number
        self.real = real
        self.text = text
        self.items = items
        self.fields = fields
        self.variant = variant
        self.frozen = frozen

export record ConstantProblem:
    code: string = 'E0405'
    message: string
    note: string = ''
    stack_noted: bool = false

export fn constant_failure(reason: string) -> ConstantProblem:
    return ConstantProblem { code: 'E0408', message: `the evaluation failed: {reason}` }

export fn boolean_value(value: bool) -> ConstantValue:
    return ConstantValue('bool', value ? 1 : 0)

export fn scalar_value(kind: string, number: int64) -> Result[ConstantValue, ConstantProblem]:
    if (kind == 'byte' and (number < 0 or number > 255)) or not fits_integer(kind, number):
        return Err(constant_failure('integer overflow'))
    return Ok(ConstantValue(kind, number))

export fn floating_value(kind: string, value: float64) -> Result[ConstantValue, ConstantProblem]:
    let rounded = kind == 'float32' ? float64(float32(value)) : value
    if not math.is_finite(rounded):
        return Err(ConstantProblem { code: 'E0407', message: 'native comptime currently embeds only finite floating-point values' })
    return Ok(ConstantValue(kind, real=rounded))

fn real_of(value: ConstantValue) -> float64:
    return floating_type(value.kind) ? value.real : float64(value.number)

export fn string_value(value: string) -> ConstantValue:
    return ConstantValue('string', text=value)

export fn constant_text(stored: ConstantValue) -> Result[string, ConstantProblem]:
    let value = stored
    loop value.kind.starts_with('Option['):
        if value.items.len() == 0:
            return Ok('None')
        value := value.items.get(0)
    if value.variant != '' and value.fields.len() == 0 and value.items.len() == 0:
        return Ok(value.variant)
    if value.kind == 'string':
        return Ok(value.text)
    if value.kind == 'char':
        return Ok(scalar_text(int32(value.number)))
    if value.kind == 'none':
        return Ok('None')
    if value.kind == 'bool':
        return Ok(value.number != 0 ? 'true' : 'false')
    if integer_type(value.kind):
        return Ok(value.number.to_string())
    if value.kind == 'float32':
        return Ok(float32(value.real).to_string())
    if value.kind == 'float64':
        return Ok(value.real.to_string())
    return Err(ConstantProblem { message: `comptime cannot format '{value.kind}' yet` })

export fn constant_cast(kind: string, value: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
    if kind == value.kind:
        return Ok(value)
    if kind.starts_with('Option['):
        let element = kind.slice(7, kind.len() - 1)
        let items = value.kind == 'none' ? [] : [try constant_cast(element, value)]
        return Ok(ConstantValue(kind, items=items))
    if kind == 'string':
        return Ok(string_value(try constant_text(value)))
    if kind == 'bool':
        return Ok(boolean_value(value.kind == 'string' ? value.text != '' : real_of(value) != 0.0))
    if floating_type(kind):
        return floating_value(kind, real_of(value))
    if integer_type(kind):
        if value.kind == 'string':
            return parse_integer(kind, value.text)
        if floating_type(value.kind):
            if value.real < -9223372036854775808.0 or value.real >= 9223372036854775808.0:
                return Err(constant_failure('the float value does not fit the integer type'))
            return scalar_value(kind, int64(value.real))
        return scalar_value(kind, value.number)
    return Err(ConstantProblem { code: 'E0407', message: `native comptime cannot embed '{kind}' yet` })

fn parse_integer(kind: string, text: string) -> Result[ConstantValue, ConstantProblem]:
    # Accumulating a negative number also covers the minimum signed value.
    let start: int64 = 0
    let end = text.len()
    loop start < end and int32(char(text.slice(start, start + 1))) in [9, 10, 11, 12, 13, 32]:
        start += 1
    let sign = start < end ? text.slice(start, start + 1) : ''
    let negative = sign == '-'
    if sign in ['+', '-']:
        start += 1
    if end > start and text.ends_with('\n'):
        end -= 1
    if start == end:
        return Err(constant_failure('invalid integer conversion'))
    let limit = negative ? LOW : -HIGH
    let result: int64 = 0
    for digit in text.slice(start, end):
        let decimal = int64(digit) - 48
        if decimal < 0 or decimal > 9 or result < -922337203685477580:
            return Err(constant_failure('invalid integer conversion'))
        let scaled = result * 10
        if scaled < limit + decimal:
            return Err(constant_failure('invalid integer conversion'))
        result := scaled - decimal
    return scalar_value(kind, negative ? result : -result)

fn product(left: int64, right: int64) -> Result[int64, ConstantProblem]:
    if left == 0 or right == 0:
        return Ok(0)
    if left == LOW or right == LOW:
        if left == 1 or right == 1:
            return Ok(LOW)
        return Err(constant_failure('integer overflow'))
    let negative = (left < 0) != (right < 0)
    let a = left < 0 ? -left : left
    let b = right < 0 ? -right : right
    let max_factor = HIGH // b
    if a > max_factor:
        if negative and HIGH % b == b - 1 and a - 1 == max_factor:
            return Ok(LOW)
        return Err(constant_failure('integer overflow'))
    let value = a * b
    return Ok(negative ? -value : value)

fn power(base: int64, count: int64, kind: string) -> Result[int64, ConstantProblem]:
    if count < 0:
        return Err(constant_failure('integer power with a negative exponent'))
    let exponent = count
    let current = base
    let result: int64 = 1
    loop exponent > 0:
        if exponent % 2 != 0:
            result := try product(result, current)
            let _ = try scalar_value(kind, result)
        exponent := exponent // 2
        if exponent != 0:
            current := try product(current, current)
            let _ = try scalar_value(kind, current)
    return Ok(result)

fn arithmetic(operator: string, left: int64, right: int64, kind: string) -> Result[int64, ConstantProblem]:
    if operator == '+':
        if (right > 0 and left > HIGH - right) or (right < 0 and left < LOW - right):
            return Err(constant_failure('integer overflow'))
        return Ok(left + right)
    if operator == '-':
        if (right > 0 and left < LOW + right) or (right < 0 and left > HIGH + right):
            return Err(constant_failure('integer overflow'))
        return Ok(left - right)
    if operator == '*':
        return product(left, right)
    if operator in ['//', '%']:
        if right == 0:
            return Err(constant_failure('division by zero'))
        if left == LOW and right == -1:
            return Err(constant_failure('integer overflow'))
        return Ok(operator == '//' ? left // right : left % right)
    if operator == '**':
        return power(left, right, kind)
    if operator == '&':
        return Ok(left & right)
    if operator == '|':
        return Ok(left | right)
    if operator == '^':
        return Ok(left ^ right)
    if operator in ['<<', '>>']:
        let bits = kind in ['byte', 'int8'] ? 8 : kind == 'int32' ? 32 : 64
        if right < 0 or right >= int64(bits):
            return Err(constant_failure('the shift count is negative, or not less than the number of bits'))
        if kind == 'byte':
            return Ok(int64(operator == '<<' ? byte(left) << byte(right) : byte(left) >> byte(right)))
        if kind == 'int8':
            return Ok(int64(operator == '<<' ? int8(left) << int8(right) : int8(left) >> int8(right)))
        if kind == 'int32':
            return Ok(int64(operator == '<<' ? int32(left) << int32(right) : int32(left) >> int32(right)))
        return Ok(operator == '<<' ? left << right : left >> right)
    return Err(ConstantProblem { message: `comptime evaluation does not support '{operator}' yet` })

fn real_binary(operator: string, left: ConstantValue, right: ConstantValue, hint: string) -> Result[ConstantValue, ConstantProblem]:
    let a = real_of(left)
    let b = real_of(right)
    let wider = hint == 'float64' or left.kind in ['int64', 'float64'] or right.kind in ['int64', 'float64']
    let kind = wider ? 'float64' : 'float32'
    if operator == '/':
        if b == 0.0:
            return Err(constant_failure('division by zero'))
        return floating_value(kind, a / b)
    return match operator:
        '+' => floating_value(kind, a + b)
        '-' => floating_value(kind, a - b)
        '*' => floating_value(kind, a * b)
        '<' => Ok(boolean_value(a < b))
        '<=' => Ok(boolean_value(a <= b))
        '>' => Ok(boolean_value(a > b))
        '>=' => Ok(boolean_value(a >= b))
        '==' => Ok(boolean_value(a == b))
        '!=' => Ok(boolean_value(a != b))
        _ => Err(ConstantProblem { message: `comptime evaluation does not support '{operator}' for floats yet` })

fn string_binary(operator: string, left: string, right: string) -> Result[ConstantValue, ConstantProblem]:
    if operator == '+':
        if left.len() + right.len() > 1048576:
            return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
        return Ok(string_value(''.join([left, right])))
    return match operator:
        '<' => Ok(boolean_value(left < right))
        '<=' => Ok(boolean_value(left <= right))
        '>' => Ok(boolean_value(left > right))
        '>=' => Ok(boolean_value(left >= right))
        '==' => Ok(boolean_value(left == right))
        '!=' => Ok(boolean_value(left != right))
        _ => Err(ConstantProblem { message: `comptime evaluation does not support '{operator}' for strings yet` })

export fn constant_binary(operator: string, left: ConstantValue, right: ConstantValue, hint: string = '') -> Result[ConstantValue, ConstantProblem]:
    if left.kind == 'string' and right.kind == 'string':
        return string_binary(operator, left.text, right.text)
    if not scalar_constant(left.kind) or not scalar_constant(right.kind):
        return Err(ConstantProblem { message: `comptime evaluation does not support '{operator}' for these types yet` })
    if operator == '/' or floating_type(left.kind) or floating_type(right.kind):
        return real_binary(operator, left, right, hint)
    let a = left.number
    let b = right.number
    if operator == '==' or operator == '!=':
        return Ok(boolean_value(operator == '==' ? a == b : a != b))
    if operator in ['<', '<=', '>', '>=']:
        let result = match operator:
            '<' => a < b
            '<=' => a <= b
            '>' => a > b
            _ => a >= b
        return Ok(boolean_value(result))
    if not integer_type(left.kind) or not integer_type(right.kind):
        return Err(ConstantProblem { message: 'comptime arithmetic currently requires integers' })
    let kind = (left.kind == 'int64' or right.kind == 'int64' ? 'int64' :
                left.kind == 'int32' or right.kind == 'int32' ? 'int32' : left.kind)
    let value = try arithmetic(operator, a, b, kind)
    return scalar_value(kind, value)

fn scalar_constant(kind: string) -> bool:
    return integer_type(kind) or floating_type(kind) or kind in ['char', 'bool', 'none']

export fn constant_unary(operator: string, value: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
    if operator == 'NOT':
        return Ok(boolean_value(value.number == 0))
    if operator == '+':
        return Ok(value)
    if operator == '~' and integer_type(value.kind):
        let inverted = value.kind == 'byte' ? value.number ^ 255 : ~value.number
        return scalar_value(value.kind, inverted)
    if operator == '-':
        if floating_type(value.kind):
            return floating_value(value.kind, -value.real)
        if value.number == LOW:
            return Err(constant_failure('integer overflow'))
        return scalar_value(value.kind, -value.number)
    return Err(ConstantProblem { message: `comptime evaluation does not support '{operator}' yet` })
