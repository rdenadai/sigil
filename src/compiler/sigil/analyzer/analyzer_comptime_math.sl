from analyzer_scalars import fits_integer, integer_type

const LOW = int64.lowest()
const HIGH = int64.highest()

export record ConstantValue:
    kind: string
    number: int64

export record ConstantProblem:
    code: string = 'E0405'
    message: string

export fn constant_failure(reason: string) -> ConstantProblem:
    return ConstantProblem { code: 'E0408', message: `cannot evaluate this comptime expression: {reason}` }

export fn boolean_value(value: bool) -> ConstantValue:
    return ConstantValue { kind: 'bool', number: value ? 1 : 0 }

export fn scalar_value(kind: string, number: int64) -> Result[ConstantValue, ConstantProblem]:
    if (kind == 'byte' and (number < 0 or number > 255)) or not fits_integer(kind, number):
        return Err(constant_failure('integer overflow'))
    return Ok(ConstantValue { kind: kind, number: number })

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
    return Err(ConstantProblem { message: `comptime evaluation does not support '{operator}' yet` })

export fn constant_binary(operator: string, left: ConstantValue, right: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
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

export fn constant_unary(operator: string, value: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
    if operator == 'NOT':
        return Ok(boolean_value(value.number == 0))
    if operator == '+':
        return Ok(value)
    if operator == '-':
        if value.number == LOW:
            return Err(constant_failure('integer overflow'))
        return scalar_value(value.kind, -value.number)
    return Err(ConstantProblem { message: `comptime evaluation does not support '{operator}' yet` })
