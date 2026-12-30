from analyzer_scalars import integer_literal
from analyzer_symbols import Signature
from parser_ast import Node
from source_unit import CompileUnit, arithmetic_proof_site

# A guard on a local list is useful even in routines with unmodeled
# effects. Never carry it over a call, mutation, rebind or loop iteration.
fn positive_length_test(condition: Node, name: string) -> int64:
    if condition.kind not in ['LogicalExpression', 'ComparisonExpression'] or condition.children.len() != 2:
        return 0
    let left = condition.children.get(0)
    let right = condition.children.get(1)
    if (left.kind != 'ClassMemberAccess' or left.value != name or left.children.len() != 1 or
        right.kind != 'IntegerLiteral'):
        return 0
    let member = left.children.get(0)
    if member.kind != 'CallExpression' or member.value != 'len' or member.children.len() != 0:
        return 0
    let limit = integer_literal(right.value)
    if limit is not int64 or limit < 0 or limit >= 9223372036854775807:
        return 0
    return match condition.token.kind:
        '>' => limit + 1
        '>=' => limit
        '==' => limit
        '!=' => limit == 0 ? 1 : 0
        _ => 0

fn guarded_access(unit: CompileUnit, expression: Node, condition: Node, locals: map[string, string]) -> None:
    if expression.kind != 'ClassMemberAccess' or expression.children.len() != 1:
        return
    let kind = locals.get(expression.value, '')
    if kind not in ['list[int8]', 'list[int32]', 'list[int64]', 'list[byte]']:
        return
    let member = expression.children.get(0)
    if member.kind != 'CallExpression' or member.value != 'get' or member.children.len() != 1:
        return
    let argument = member.children.get(0)
    if argument.kind != 'IntegerLiteral':
        return
    let index = integer_literal(argument.value)
    if index is int64 and index >= 0 and index < positive_length_test(condition, expression.value):
        unit.verified_arithmetic.add(arithmetic_proof_site(member.token, kind, 'get'))

fn immediate_read(unit: CompileUnit, statement: Node, condition: Option[Node], locals: map[string, string]) -> None:
    if statement.kind == 'AssignmentExpression':
        if statement.token.kind != ':=' or statement.children.get(0).kind != 'Identifier':
            return
    else if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement']:
        return
    if statement.children.len() == 0:
        return
    let expression = statement.children.get(statement.children.len() - 1)
    if expression.kind == 'TernaryExpression':
        guarded_access(unit, expression.children.get(1), expression.children.get(0), locals)
    else if condition is Node:
        guarded_access(unit, expression, condition, locals)

export fn guarded_sequence_reads(unit: CompileUnit, routine: Signature, kinds: map[string, string]) -> None:
    if routine.asynchronous or routine.proof_only or routine.generics.names.len() != 0:
        return
    let locals: map[string, string] = {}
    for index in 0..routine.parameters.len():
        locals.set(routine.parameters.get(index).value, routine.parameter_types.get(index))
    for node in routine.body:
        if node.kind == 'ConditionalStatement':
            for branch in node.children:
                if branch.kind != 'ElseStatement' and branch.children.len() == 2:
                    let body = branch.children.get(1).children
                    if body.len() > 0:
                        immediate_read(unit, body.get(0), branch.children.get(0), locals)
        else:
            immediate_read(unit, node, None, locals)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration']:
            let key = arithmetic_proof_site(node.token, node.kind, node.value)
            locals.set(node.value, kinds.get(key, ''))
