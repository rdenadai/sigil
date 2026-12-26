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
            return scalar(kind) or kind == 'list[byte]' ? None : PurityFailure { token: node.token }
        if node.kind == 'TypeAnnotation':
            return None
        if node.kind == 'ClassMemberAccess':
            if node.children.len() != 1:
                return PurityFailure { token: node.token }
            let member = node.children.get(0)
            if node.value == 'self' and member.children.len() == 0 and member.kind in ['Identifier', 'ClassMemberAccess']:
                if scalar(fields.get(member.value, '')):
                    return None
            let kind = locals.get(node.value, globals.get(node.value, ''))
            return self.read_member(member, kind, locals, globals, fields, visiting)
        if node.kind == 'ReceiverMember':
            let receiver = node.children.get(0)
            let checked = self.node(receiver, locals, globals, fields, visiting)
            if checked is PurityFailure:
                return checked
            if receiver.kind == 'StringLiteral' or receiver.kind == 'StringTemplate':
                return self.read_member(node.children.get(1), 'string', locals, globals, fields, visiting)
            return PurityFailure { token: node.token }
        if node.kind == 'CallExpression':
            return self.call(node, locals, globals, fields, visiting)
        if node.kind == 'AssignmentExpression':
            let target = node.children.get(0)
            if target.kind != 'Identifier' or not scalar(locals.get(target.value, '')):
                return PurityFailure { token: node.token }
        else if node.kind == 'ForStatement':
            let source = node.children.get(1)
            if (source.kind != 'StringLiteral' and source.kind != 'StringTemplate' and
                (source.kind != 'Identifier' or locals.get(source.value, globals.get(source.value, '')) != 'string')):
                return PurityFailure { token: source.token }
        else if node.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement', 'BinaryExpression',
                                  'LogicalExpression', 'UnaryExpression', 'Parenthesized', 'TernaryExpression',
                                  'IfStatement', 'ElseIfStatement', 'ElseStatement', 'ConditionalStatement', 'Block',
                                  'NumberLiteral', 'IntegerLiteral', 'FloatLiteral', 'ComplexLiteral',
                                  'CharLiteral', 'ByteLiteral', 'StringLiteral', 'BooleanLiteral', 'NoneLiteral',
                                  'CastExpression', 'AssertStatement', 'Newline', 'LoopStatement', 'LoopCondition',
                                  'BreakStatement', 'ContinueStatement', 'MatchExpression', 'MatchStatement',
                                  'MatchArm', 'ResultPattern', 'IdentifierPattern', 'WildcardPattern', 'BindingPattern',
                                  'RecordLiteral', 'NamedArgument', 'ListLiteral', 'StringTemplate', 'TemplateText',
                                  'RangeExpression', 'ForBindings']:
            return PurityFailure { token: node.token }
        for child in node.children:
            let failure = self.node(child, locals, globals, fields, visiting)
            if failure is PurityFailure:
                return failure
        return None

    fn read_member(self, member: Node, kind: string, locals: map[string, string], globals: map[string, string],
                   fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        let reading = (kind == 'list[byte]' and member.value in ['get', 'len'] or
                       kind == 'string' and member.value in ['len', 'contains', 'slice', 'starts_with', 'ends_with',
                           'trim', 'lower', 'upper', 'replace', 'split', 'join', 'find', 'pad_start', 'pad_end'])
        if not reading or member.kind != 'CallExpression':
            return PurityFailure { token: member.token }
        for argument in member.children:
            let failure = self.node(argument, locals, globals, fields, visiting)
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
        if index < 0 and node.value in ['Ok', 'Err', 'len', 'abs', 'range']:
            return None
        if index < 0:
            return PurityFailure { token: node.token }
        let callee = self.functions.get(index)
        if callee.parameters.len() != node.children.len() or callee.asynchronous or callee.blocking or callee.effects.len() != 0:
            return PurityFailure { token: node.token }
        if callee.native_intrinsic != '':
            return callee.pure ? None : PurityFailure { token: node.token }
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
