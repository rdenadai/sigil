# Bit and shift operators over literals only. They take the type that the
# expression is used as, and a shift runs in the width of that type.
from parser_ast import Node
from analyzer_comptime_math import ConstantValue, constant_binary
from analyzer_records import RecordLayouts, signed_integer_literal
from analyzer_scalars import fits_integer

const BITS = ['&', '|', '^', '<<', '>>']
const ARITHMETIC = ['+', '-', '*', '//', '%', '**']

fn literal_integers(node: Node) -> bool:
    if node.kind == 'IntegerLiteral':
        return true
    if node.kind == 'Parenthesized' or node.kind == 'UnaryExpression' and node.token.kind in ['+', '-', '~']:
        return literal_integers(node.children.get(0))
    return (node.kind == 'BinaryExpression' and (node.token.kind in BITS or node.token.kind in ARITHMETIC) and
            literal_integers(node.children.get(0)) and literal_integers(node.children.get(1)))

fn has_bit_operator(node: Node) -> bool:
    if node.kind == 'BinaryExpression' and node.token.kind in BITS:
        return true
    for child in node.children:
        if has_bit_operator(child):
            return true
    return false

# Integer literals under arithmetic with at least one bit or shift operator.
export fn bit_literal(node: Node) -> bool:
    return node.kind in ['BinaryExpression', 'Parenthesized', 'UnaryExpression'] and literal_integers(node) and has_bit_operator(node)

# A `? :` or `match` with such a value among its arms.
export fn bit_choice(node: Node) -> bool:
    if node.kind == 'Parenthesized':
        return bit_choice(node.children.get(0))
    if node.kind == 'TernaryExpression':
        let left = node.children.get(1)
        let right = node.children.get(2)
        return bit_literal(left) or bit_literal(right) or bit_choice(left) or bit_choice(right)
    if node.kind != 'MatchExpression':
        return false
    for index in 1..node.children.len():
        let arm = node.children.get(index)
        let value = arm.children.get(arm.children.len() - 1)
        if bit_literal(value) or bit_choice(value):
            return true
    return false

# The value in `kind`, or why there is none. Arithmetic, `&`, `|`, `^` and `~`
# are exact in int64; only a shift depends on the width.
export fn literal_integer(node: Node, kind: string) -> Result[int64, string]:
    if node.kind == 'Parenthesized':
        return literal_integer(node.children.get(0), kind)
    let signed = signed_integer_literal(node)
    if signed is int64:
        return Ok(signed)
    let operator = node.token.kind
    if node.kind == 'UnaryExpression':
        let inner = try literal_integer(node.children.get(0), kind)
        if operator == '-' and inner == int64.lowest():
            return Err('integer overflow')
        return Ok(operator == '-' ? -inner : operator == '~' ? ~inner : inner)
    if node.kind != 'BinaryExpression':
        return Err('Integer literal is out of range')
    let left = try literal_integer(node.children.get(0), kind)
    let right = try literal_integer(node.children.get(1), kind)
    if operator == '&':
        return Ok(left & right)
    if operator == '|':
        return Ok(left | right)
    if operator == '^':
        return Ok(left ^ right)
    let shift = operator in ['<<', '>>']
    if shift:
        let width: int64 = kind == 'int8' ? 8 : kind == 'int32' ? 32 : 64
        if right < 0 or right >= width:
            return Err(`Shift count {right} is out of range for {kind}`)
        if not fits_integer(kind, left):
            return Err(`Value {left} out of range for {kind}`)
    if operator == '**' and (right < 0 or right >= 64):
        return Err(right < 0 ? 'integer power with a negative exponent' : 'integer overflow')
    if operator == '%' and right == -1:
        return Ok(0)
    let width = shift ? kind : 'int64'
    return match constant_binary(operator, ConstantValue(width, left), ConstantValue(width, right)):
        Ok(value) => Ok(value.number)
        Err(problem) => Err(problem.message)

# The integer type that a bit literal takes where `expected` is wanted,
# or '' when the expected type leaves it as it is.
export fn literal_target(records: RecordLayouts, expected: string) -> string:
    let target = expected
    loop records.base(target) == 'Option':
        target := records.arguments(target).get(0)
    if records.base(target) != 'Union':
        return target
    let members = records.arguments(target)
    if members.contains('int32'):
        return ''
    return members.contains('int64') ? 'int64' : members.contains('int8') ? 'int8' : ''
