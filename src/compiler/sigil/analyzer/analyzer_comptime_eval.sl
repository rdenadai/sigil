from analyzer_comptime_math import ConstantProblem, ConstantValue, boolean_value, constant_binary, constant_failure, constant_unary, scalar_value
from analyzer_scalars import fits_int32, integer_literal, integer_type, type_name
from analyzer_symbols import Signature
from parser_ast import Node

const MAX_DEPTH: int64 = 128
const MAX_STEPS: int64 = 50000

export fn constant_site(node: Node) -> string:
    return `{node.token.line}:{node.token.column}`

fn unknown_value(name: string) -> ConstantProblem:
    return ConstantProblem { message: `the value of '{name}' is not known at compile time` }

fn unsupported(node: Node) -> ConstantProblem:
    return ConstantProblem { message: `comptime evaluation does not support {node.kind} yet` }

fn step_limit() -> ConstantProblem:
    return ConstantProblem { code: 'E0409', message: 'comptime evaluation exceeded its step or recursion limit' }

fn effectful() -> ConstantProblem:
    return ConstantProblem { code: 'E0406', message: 'this comptime expression can perform an effect' }

fn scoped_values(original: map[string, ConstantValue]) -> map[string, ConstantValue]:
    let result: map[string, ConstantValue] = {}
    for name in original.keys():
        result.set(name, original.get(name, ConstantValue { kind: 'none', number: 0 }))
    return result

export class ConstantEvaluator:
    functions: map[string, Signature]
    globals: map[string, ConstantValue]
    steps: int64 = 0

    fn new(functions: map[string, Signature], globals: map[string, ConstantValue]):
        self.functions = functions
        self.globals = globals

    pub fn expression(self, node: Node, locals: map[string, ConstantValue], depth: int64 = 0) -> Result[ConstantValue, ConstantProblem]:
        self.steps += 1
        if self.steps > MAX_STEPS or depth > MAX_DEPTH:
            return Err(step_limit())
        if node.kind == 'IntegerLiteral':
            let value = integer_literal(node.value)
            if value is int64:
                return Ok(ConstantValue { kind: fits_int32(value) ? 'int32' : 'int64', number: value })
            return Err(constant_failure('integer literal is out of range'))
        if node.kind == 'BooleanLiteral':
            return Ok(boolean_value(node.value.lower() == 'true'))
        if node.kind == 'Identifier':
            let value = locals.get(node.value)
            return value is ConstantValue ? Ok(value) : Err(unknown_value(node.value))
        if node.kind in ['Parenthesized', 'ComptimeExpression']:
            return self.expression(node.children.get(0), locals, depth + 1)
        if node.kind == 'UnaryExpression':
            let value = try self.expression(node.children.get(0), locals, depth + 1)
            return constant_unary(node.token.kind, value)
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            return self.binary_expression(node, locals, depth + 1)
        if node.kind == 'TernaryExpression':
            let condition = try self.expression(node.children.get(0), locals, depth + 1)
            let branch = condition.number != 0 ? 1 : 2
            return self.expression(node.children.get(branch), locals, depth + 1)
        if node.kind == 'CastExpression':
            let source = try self.expression(node.children.get(0), locals, depth + 1)
            let kind = type_name(node.value)
            if kind == 'bool':
                return Ok(boolean_value(source.number != 0))
            if integer_type(kind):
                return scalar_value(kind, source.number)
            return Err(unsupported(node))
        if node.kind == 'CallExpression':
            return self.function_call(node, locals, depth + 1)
        if node.kind in ['AwaitExpression', 'PerformExpression', 'HandleExpression']:
            return Err(effectful())
        return Err(unsupported(node))

    fn binary_expression(self, node: Node, locals: map[string, ConstantValue], depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let left = try self.expression(node.children.get(0), locals, depth)
        let operator = node.token.kind
        if operator == 'AND' and left.number == 0:
            return Ok(boolean_value(false))
        if operator == 'OR' and left.number != 0:
            return Ok(boolean_value(true))
        let right = try self.expression(node.children.get(1), locals, depth)
        if operator in ['AND', 'OR']:
            return Ok(boolean_value(right.number != 0))
        return constant_binary(operator, left, right)

    fn function_call(self, node: Node, caller: map[string, ConstantValue], depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let signature = self.functions.get(node.value)
        if signature is not Signature:
            if node.value in ['print', 'input', 'read_line']:
                return Err(effectful())
            return Err(ConstantProblem { message: `cannot evaluate '{node.value}' at compile time` })
        if signature.c_import_name != '':
            return Err(ConstantProblem { message: `comptime cannot call '{node.value}', because the compiler does not have the C function` })
        if signature.asynchronous or signature.blocking or signature.effects.len() != 0:
            return Err(effectful())
        if signature.generics.names.len() > 0 or signature.parameters.len() != node.children.len():
            return Err(unsupported(node))
        let locals = scoped_values(self.globals)
        for index in 0..signature.parameters.len():
            let argument = try self.expression(node.children.get(index), caller, depth)
            let parameter = signature.parameters.get(index)
            let kind = signature.parameter_types.get(index)
            if not integer_type(kind) and kind != 'bool':
                return Err(unsupported(parameter))
            locals.set(parameter.value, try scalar_value(kind, argument.number))
        let result = try self.block(signature.body, locals, depth)
        if result is ConstantValue and (integer_type(signature.return_type) or signature.return_type == 'bool'):
            return scalar_value(signature.return_type, result.number)
        return Err(ConstantProblem { code: 'E0407', message: `cannot embed the result of '{node.value}' in this comptime expression` })

    fn branch_statement(self, node: Node, locals: map[string, ConstantValue], depth: int64) -> Result[Option[ConstantValue], ConstantProblem]:
        for branch in node.children:
            if branch.kind == 'ElseStatement':
                return self.block(branch.children, scoped_values(locals), depth + 1)
            let condition = try self.expression(branch.children.get(0), locals, depth + 1)
            if condition.number != 0:
                return self.block(branch.children.get(1).children, scoped_values(locals), depth + 1)
        return Ok(None)

    fn store_local(self, node: Node, locals: map[string, ConstantValue], depth: int64) -> Result[None, ConstantProblem]:
        let size = node.children.len()
        if size == 0 or node.children.get(size - 1).kind == 'TypeAnnotation':
            return Err(unsupported(node))
        let value = try self.expression(node.children.get(size - 1), locals, depth)
        let kind = size == 2 ? type_name(node.children.get(0).token.kind) : value.kind
        if not integer_type(kind) and kind != 'bool':
            return Err(unsupported(node))
        locals.set(node.value, try scalar_value(kind, value.number))
        return Ok(None)

    fn block(self, body: list[Node], locals: map[string, ConstantValue], depth: int64) -> Result[Option[ConstantValue], ConstantProblem]:
        for statement in body:
            if statement.kind == 'ReturnStatement' and statement.children.len() == 1:
                return Ok(try self.expression(statement.children.get(0), locals, depth + 1))
            if statement.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                try self.store_local(statement, locals, depth + 1)
            else if statement.kind == 'ConditionalStatement':
                let result = try self.branch_statement(statement, locals, depth + 1)
                if result is ConstantValue:
                    return Ok(result)
            else if statement.kind == 'AssertStatement':
                let condition = try self.expression(statement.children.get(0), locals, depth + 1)
                if condition.number == 0:
                    return Err(constant_failure('assertion failed'))
            else if statement.kind == 'CallExpression':
                let _ = try self.function_call(statement, locals, depth + 1)
            else:
                return Err(unsupported(statement))
        return Ok(None)
