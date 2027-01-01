from analyzer_classes import ClassLayout, ClassMethod
from analyzer_collections import mutates_collection
from analyzer_records import RecordLayout, RecordLayouts
from lexer_core import Token
from parser_ast import Node
from analyzer_symbols import Binding, Signature

export record PurityFailure:
    token: Token
    description: string = ''
    action: string = ''
    reason: string = ''
    note: string = ''
    code: string = ''
    copied: bool = false
    help: string = ''

fn scalar(kind: string) -> bool:
    return kind in ['int8', 'int32', 'int64', 'byte', 'char', 'bool', 'float32', 'float64', 'complex', 'string', 'none']

fn bindings_for(scope: string, bindings: list[Binding]) -> map[string, string]:
    let types: map[string, string] = {}
    for binding in bindings:
        if binding.scope == scope:
            let previous = types.get(binding.name, binding.type_name)
            types.set(binding.name, previous == binding.type_name ? previous : '')
    return types

export fn purity_site(node: Node) -> string:
    return `{node.token.line}:{node.token.column}:{node.kind}`

class PurityProof:
    functions: list[Signature]
    indices: map[string, int64]
    bindings: list[Binding]
    records: RecordLayouts
    module_name: string
    text_evaluations: map[string, string]
    # Callees without a failure. A failure ends the whole proof, so a chain of
    # calls needs one visit of each function.
    proven: set[string] = {}
    # The bindings of each scope, and the types of the module, so that a check does not read all bindings.
    scoped: map[string, list[Binding]] = {}
    module_types: map[string, string] = {}

    fn new(functions: list[Signature], indices: map[string, int64], bindings: list[Binding],
           records: RecordLayouts, module_name: string, text_evaluations: map[string, string]):
        self.functions = functions
        self.indices = indices
        self.bindings = bindings
        self.records = records
        self.module_name = module_name
        self.text_evaluations = text_evaluations
        for binding in bindings:
            let group = self.scoped.get(binding.scope, [])
            group.append(binding)
            self.scoped.set(binding.scope, group)
            if binding.scope == 'module':
                self.module_types.set(binding.name, binding.mutable ? '' : binding.type_name)

    fn check(self, signature: Signature, scope: string, fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        if signature.asynchronous or signature.generics.names.len() > 0 or signature.finish_parameter != '':
            return PurityFailure { token: signature.token }
        if visiting.contains(scope):
            return None
        visiting.add(scope)
        let locals = bindings_for(scope, self.scoped.get(scope, []))
        if signature.name.starts_with('<lambda:'):
            # Lambda parameters were bound in the enclosing lexical scope.
            # Resolve shadowing from the lambda's own signature.
            for index in 0..signature.parameters.len():
                locals.set(signature.parameters.get(index).value, signature.parameter_types.get(index))
        for node in signature.body:
            let failure = self.node(node, locals, self.module_types, fields, visiting)
            if failure is PurityFailure:
                let _ = visiting.remove(scope)
                return failure
        let _ = visiting.remove(scope)
        return None

    fn node(self, node: Node, locals: map[string, string], globals: map[string, string], fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        if node.kind == 'VerifiedRefinement':
            return self.node(node.children.get(0), locals, globals, fields, visiting)
        if node.kind == 'Identifier':
            let kind = locals.get(node.value, globals.get(node.value, ''))
            return scalar(kind) or kind == 'list[byte]' ? None : PurityFailure { token: node.token }
        if node.kind == 'TypeAnnotation':
            return None
        if node.kind == 'ContractClause' and node.value in ['requires', 'ensures', 'invariant', 'decreases']:
            return self.node(node.children.get(0), locals, globals, fields, visiting)
        if node.kind == 'ClassMemberAccess':
            if node.children.len() != 1:
                return PurityFailure { token: node.token }
            let member = node.children.get(0)
            if locals.get(node.value) is None and member.kind == 'CallExpression':
                if self.records.base(globals.get(node.value, '')) == 'list':
                    # The deeper proof knows if a constant list escaped.
                    return PurityFailure { token: node.token }
                let failure = self.module_mutation(node, member)
                if failure is PurityFailure:
                    return failure
            if node.value == 'self' and member.kind in ['Identifier', 'ClassMemberAccess']:
                let field_kind = fields.get(member.value, '')
                if member.children.len() == 0 and scalar(field_kind):
                    return None
                if member.children.len() == 1 and field_kind != '':
                    return self.read_member(member.children.get(0), field_kind, locals, globals, fields, visiting)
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
        if node.kind == 'CastExpression':
            let kind = self.text_evaluations.get(purity_site(node))
            if kind is string:
                return self.text_value(node.children.get(0), node, kind, locals, globals, fields, visiting)
        if node.kind == 'StringTemplate':
            for part in node.children:
                let kind = self.text_evaluations.get(purity_site(part))
                let failure = kind is string ? self.text_value(part, part, kind, locals, globals, fields, visiting) :
                              self.node(part, locals, globals, fields, visiting)
                if failure is PurityFailure:
                    return failure
            return None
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
                                  'JunctionLiteral', 'IndexExpression',
                                  'NamedArgument', 'ListLiteral', 'StringTemplate', 'TemplateText',
                                  'RangeExpression', 'ForBindings']:
            return PurityFailure { token: node.token }
        for child in node.children:
            let failure = self.node(child, locals, globals, fields, visiting)
            if failure is PurityFailure:
                return failure
        return None

    fn read_member(self, member: Node, kind: string, locals: map[string, string], globals: map[string, string],
                   fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        if kind != '' and member.kind == 'CallExpression' and member.value == 'to_string':
            let receiver = self.text_evaluations.get(purity_site(member))
            if receiver is string:
                return self.render_text(receiver, member, visiting, {})
        let reading = (kind == 'list[byte]' and member.value == 'get' or
                       self.records.base(kind) == 'list' and member.value == 'len' or
                       kind == 'string' and member.value in ['len', 'contains', 'slice', 'starts_with', 'ends_with',
                           'trim', 'lower', 'upper', 'replace', 'split', 'join', 'find', 'pad_start', 'pad_end'])
        if not reading or member.kind != 'CallExpression':
            return PurityFailure { token: member.token }
        for argument in member.children:
            let failure = self.node(argument, locals, globals, fields, visiting)
            if failure is PurityFailure:
                return failure
        return None

    fn module_mutation(self, node: Node, member: Node) -> Option[PurityFailure]:
        let name = node.value
        if mutates_collection(member.value):
            for binding in self.bindings:
                if (binding.scope == 'module' and binding.name == name and binding.mutable and
                    self.records.base(binding.type_name) in ['list', 'array', 'map', 'set']):
                    let action = `changes the module variable '{name}'`
                    return PurityFailure { token: node.token, description: action, action: action, reason: action }
        return None

    fn text_value(self, value: Node, site: Node, kind: string, locals: map[string, string], globals: map[string, string],
                  fields: map[string, string], visiting: set[string]) -> Option[PurityFailure]:
        if value.kind != 'Identifier' or locals.get(value.value, '') == '':
            let failure = self.node(value, locals, globals, fields, visiting)
            if failure is PurityFailure:
                return failure
        return self.render_text(kind, site, visiting, {})

    fn render_text(self, kind: string, site: Node, visiting: set[string], seen: set[string]) -> Option[PurityFailure]:
        if scalar(kind) or not seen.add(kind):
            return None
        let base = self.records.base(kind)
        if self.records.class_layouts.get(base) is ClassLayout:
            return self.render_objects(base, site, visiting)
        let layout = self.records.get(kind)
        if layout is RecordLayout:
            let bindings = self.records.bindings(layout, kind)
            for field in layout.fields:
                let failure = self.render_text(self.records.substitute(field.kind, bindings), site, visiting, seen)
                if failure is PurityFailure:
                    return failure
            return None
        if base not in ['list', 'array', 'set', 'map', 'tuple', 'tuple...', 'Option', 'Result', 'Union']:
            return PurityFailure { token: site.token }
        let parts = self.records.arguments(kind)
        let count = base == 'array' ? 1 : parts.len()
        for index in 0..count:
            let failure = self.render_text(parts.get(index), site, visiting, seen)
            if failure is PurityFailure:
                return failure
        return None

    fn render_objects(self, base: string, site: Node, visiting: set[string]) -> Option[PurityFailure]:
        if self.module_name != '$entry':
            # An importing module can introduce subclasses after this proof.
            let owner = self.records.root_method(base, 'to_string')
            if owner is ClassLayout:
                let method = owner.methods.get('to_string')
                if method is ClassMethod and method.signature.pure and self.records.has_core_method(base, 'to_string'):
                    return None
            return PurityFailure { token: site.token }
        let seen: set[string] = {}
        for candidate in self.records.class_layouts.values():
            if not candidate.order.contains(base):
                continue
            for name in candidate.order:
                let owner = self.records.class_layouts.get(name)
                if owner is not ClassLayout:
                    return PurityFailure { token: site.token }
                let method = owner.methods.get('to_string')
                if method is not ClassMethod:
                    continue
                if not self.records.has_core_method(candidate.name, 'to_string') or owner.module_name != self.module_name:
                    return PurityFailure { token: site.token }
                let scope = `{owner.node.value}.to_string`
                if seen.add(scope):
                    if method.derived != '':
                        return PurityFailure { token: site.token }
                    let fields: map[string, string] = {}
                    for field in owner.fields.values():
                        fields.set(field.node.value, field.kind)
                    let failure = self.check(method.signature, scope, fields, visiting)
                    if failure is PurityFailure:
                        return self.call_failure(site, scope, method.signature, failure)
                break
        return None

    fn call_failure(self, node: Node, name: string, callee: Signature, failure: PurityFailure) -> PurityFailure:
        if failure.description == '' or callee.pure:
            return PurityFailure { token: node.token }
        let action = `calls '{name}'`
        let first_note = `'{name}' {failure.action} at line {failure.token.line}`
        let note = failure.note == '' ? first_note : '; '.join([first_note, failure.note])
        return PurityFailure { token: node.token, description: `{action}, which {failure.reason}`,
                               action: action, reason: failure.reason, note: note }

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
        if self.proven.contains(callee.name):
            return None
        let failure = self.check(callee, callee.name, {}, visiting)
        if failure is PurityFailure:
            return self.call_failure(node, callee.name, callee, failure)
        self.proven.add(callee.name)
        return None

export fn prove_pure(signature: Signature, scope: string, fields: map[string, string], functions: list[Signature],
                     indices: map[string, int64], bindings: list[Binding], records: RecordLayouts, module_name: string,
                     text_evaluations: map[string, string]) -> Option[PurityFailure]:
    return PurityProof(functions, indices, bindings, records, module_name, text_evaluations).check(signature, scope, fields, {})
