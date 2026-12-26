from lexer_core import Token
from parser_ast import Node
from analyzer_symbols import Binding, Signature

export record PurityFailure:
    token: Token
    description: string = ''
    action: string = ''
    reason: string = ''
    note: string = ''

fn scalar(kind: string) -> bool:
    return kind in ['int8', 'int32', 'int64', 'byte', 'char', 'bool', 'float32', 'float64', 'complex', 'string', 'none']

fn bindings_for(scope: string, bindings: list[Binding]) -> map[string, string]:
    let types: map[string, string] = {}
    for binding in bindings:
        if binding.scope == scope:
            let previous = types.get(binding.name, binding.type_name)
            types.set(binding.name, previous == binding.type_name ? previous : '')
    return types

class PurityProof:
    functions: list[Signature]
    indices: map[string, int64]
    bindings: list[Binding]

    fn new(functions: list[Signature], indices: map[string, int64], bindings: list[Binding]):
        self.functions = functions
        self.indices = indices
        self.bindings = bindings

    fn check(self, signature: Signature, scope: string, fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        if signature.asynchronous or signature.generics.names.len() > 0:
            return PurityFailure { token: signature.token }
        if visiting.contains(scope):
            return None
        visiting.add(scope)
        let locals = bindings_for(scope, self.bindings)
        let globals: map[string, string] = {}
        for binding in self.bindings:
            if binding.scope == 'module':
                globals.set(binding.name, binding.mutable ? '' : binding.type_name)
        for node in signature.body:
            let failure = self.node(node, locals, globals, fields, visiting)
            if failure is PurityFailure:
                let _ = visiting.remove(scope)
                return failure
        let _ = visiting.remove(scope)
        return None

    fn node(self, node: Node, locals: map[string, string], globals: map[string, string], fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        if node.kind == 'Identifier':
            let kind = locals.get(node.value, globals.get(node.value, ''))
            return scalar(kind) ? None : PurityFailure { token: node.token }
        if node.kind == 'TypeAnnotation':
            return None
        if node.kind == 'ClassMemberAccess':
            if node.value == 'self' and node.children.len() == 1 and node.children.get(0).children.len() == 0 and node.children.get(0).kind in ['Identifier', 'ClassMemberAccess']:
                let kind = fields.get(node.children.get(0).value, '')
                if scalar(kind):
                    return None
            return PurityFailure { token: node.token }
        if node.kind == 'CallExpression':
            return self.call(node, locals, globals, fields, visiting)
        if node.kind == 'AssignmentExpression':
            let target = node.children.get(0)
            if target.kind != 'Identifier' or not scalar(locals.get(target.value, '')):
                return PurityFailure { token: node.token }
        else if node.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement', 'BinaryExpression',
                                  'LogicalExpression', 'UnaryExpression', 'Parenthesized', 'TernaryExpression',
                                  'IfStatement', 'ElseIfStatement', 'ElseStatement', 'ConditionalStatement', 'Block',
                                  'NumberLiteral', 'IntegerLiteral', 'FloatLiteral', 'ComplexLiteral',
                                  'CharLiteral', 'ByteLiteral', 'StringLiteral', 'BooleanLiteral', 'NoneLiteral',
                                  'CastExpression', 'AssertStatement', 'Newline', 'LoopStatement', 'LoopCondition',
                                  'BreakStatement', 'ContinueStatement']:
            return PurityFailure { token: node.token }
        for child in node.children:
            let failure = self.node(child, locals, globals, fields, visiting)
            if failure is PurityFailure:
                return failure
        return None

    fn call(self, node: Node, locals: map[string, string], globals: map[string, string], fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        if locals.get(node.value) is not None or globals.get(node.value) is not None:
            return PurityFailure { token: node.token }
        for child in node.children:
            let failure = self.node(child, locals, globals, fields, visiting)
            if failure is PurityFailure:
                return failure
        if node.value == 'print':
            return PurityFailure { token: node.token, description: 'prints', action: 'prints', reason: 'prints' }
        let index = self.indices.get(node.value, -1)
        if index < 0:
            return PurityFailure { token: node.token }
        let callee = self.functions.get(index)
        if callee.parameters.len() != node.children.len() or not scalar(callee.return_type):
            return PurityFailure { token: node.token }
        let failure = self.check(callee, callee.name, {}, visiting)
        if failure is PurityFailure:
            if failure.description != '' and not callee.pure:
                let action = `calls '{callee.name}'`
                let first_note = `'{callee.name}' {failure.action} at line {failure.token.line}`
                let note = failure.note == '' ? first_note : '; '.join([first_note, failure.note])
                return PurityFailure { token: node.token, description: `{action}, which {failure.reason}`,
                                       action: action, reason: failure.reason, note: note }
            return PurityFailure { token: node.token }
        return None

export fn prove_pure(signature: Signature, scope: string, fields: map[string, string], functions: list[Signature],
                     indices: map[string, int64], bindings: list[Binding]) -> Option[PurityFailure]:
    return PurityProof(functions, indices, bindings).check(signature, scope, fields, {})
