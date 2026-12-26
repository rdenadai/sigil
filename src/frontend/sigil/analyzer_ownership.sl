from lexer_core import Token
from parser_ast import Node
from analyzer_classes import ClassLayout, ClassMethod
from analyzer_records import RecordLayouts
from analyzer_symbols import AnalysisIssue, Binding, Signature

export record OwnershipResult:
    issue: Option[AnalysisIssue] = None
    unsupported: Option[Token] = None

class OwnedPlace:
    pub name: string
    pub kind: string
    pub word: string
    pub declared: Token
    pub ended: Option[Token] = None
    pub reason: string = ''

    fn new(name: string, kind: string, word: string, declared: Token):
        self.name = name
        self.kind = kind
        self.word = word
        self.declared = declared

class StraightOwnership:
    places: map[string, OwnedPlace] = {}
    finishers: map[string, Signature]
    bindings: list[Binding]
    scope: string
    records: RecordLayouts
    result: OwnershipResult = OwnershipResult {}

    fn new(finishers: map[string, Signature], bindings: list[Binding], scope: string, records: RecordLayouts):
        self.finishers = finishers
        self.bindings = bindings
        self.scope = scope
        self.records = records

    fn unknown(self, token: Token) -> None:
        if self.result.issue is None and self.result.unsupported is None:
            self.result := OwnershipResult { unsupported: token }

    fn problem(self, place: OwnedPlace, token: Token, code: string, message: string, help: string = '') -> None:
        if self.result.issue is not None or self.result.unsupported is not None:
            return
        let note = ''.join(['`', place.name, '` is declared on line ', string(place.declared.line)])
        let ended = place.ended
        if ended is Token:
            note := `{note} and {place.reason} on line {ended.line}`
        self.result := OwnershipResult {
            issue: AnalysisIssue { token: token, code: code, message: ''.join(['`', place.name, '` ', message]), note: note, help: help }
        }

    fn use(self, node: Node, position: string) -> None:
        let place = self.places.get(node.value)
        if place is not OwnedPlace:
            return
        if place.ended is not None:
            self.problem(place, node.token, 'E0395', `was {place.reason} above`)
        else if position == 'alias':
            self.problem(place, node.token, 'E0395', `is {place.word} and cannot have a second name`,
                         help=''.join(['Use `', place.name, '` itself: this value has one name']))
        else if position == 'return':
            place.ended := node.token
            place.reason := 'returned'

    fn call(self, node: Node) -> None:
        let target = self.finishers.get(node.value)
        let finishing = target is Signature and target.finish_parameter != ''
        let argument: Option[Node] = None
        if target is Signature and target.finish_parameter != '':
            if target.parameters.len() != node.children.len():
                self.unknown(node.token)
                return
            for index in 0..target.parameters.len():
                if target.parameters.get(index).value == target.finish_parameter:
                    argument := node.children.get(index)
        for child in node.children:
            if self.mentions_owned(child) and not finishing and node.value != 'print':
                self.unknown(child.token)
                return
            if child.kind in ['NamedArgument', 'TypeArguments', 'SpreadExpression']:
                self.unknown(child.token)
                return
            self.expression(child, 'read')
        if finishing and argument is Node and self.mentions_owned(argument):
            if argument.kind != 'Identifier':
                self.unknown(argument.token)
                return
            let place = self.places.get(argument.value)
            if place is OwnedPlace and place.ended is None:
                place.ended := node.token
                place.reason := ''.join(['finished by `', node.value, '`'])

    fn mentions_owned(self, node: Node) -> bool:
        if node.kind in ['Identifier', 'ClassMemberAccess'] and self.places.get(node.value) is not None:
            return true
        for child in node.children:
            if self.mentions_owned(child):
                return true
        return false

    fn ends_receiver(self, place: OwnedPlace, method: string) -> bool:
        let layout = self.records.class_layouts.get(self.records.base(place.kind))
        if layout is ClassLayout:
            for ancestor in layout.order:
                let owner = self.records.class_layouts.get(ancestor)
                if owner is ClassLayout:
                    let candidate = owner.methods.get(method)
                    if candidate is ClassMethod and candidate.signature.finish_parameter == 'self':
                        return true
        return false

    fn read_member(self, node: Node) -> None:
        self.use(node, 'read')
        if node.children.len() != 1:
            self.unknown(node.token)
            return
        let member = node.children.get(0)
        if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
            return
        if member.kind != 'CallExpression' or member.children.len() != 0:
            self.unknown(member.token)
            return
        let place = self.places.get(node.value)
        if place is OwnedPlace and place.ended is None and self.ends_receiver(place, member.value):
            place.ended := member.token
            place.reason := ''.join(['finished by `', member.value, '`'])

    fn expression(self, node: Node, position: string) -> None:
        if self.result.issue is not None or self.result.unsupported is not None:
            return
        if node.kind == 'Identifier':
            self.use(node, position)
            return
        if node.kind == 'CallExpression':
            self.call(node)
            return
        if node.kind == 'ClassMemberAccess':
            self.read_member(node)
            return
        if node.kind == 'Parenthesized':
            self.expression(node.children.get(0), position)
            return
        if node.kind in ['TypeAnnotation', 'IntegerLiteral', 'FloatLiteral', 'CharLiteral', 'ByteLiteral',
                         'StringLiteral', 'BooleanLiteral', 'NoneLiteral', 'ComplexLiteral', 'SourceEnd']:
            return
        if node.kind == 'BinaryExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['-', '+', 'NOT', '~']:
            for child in node.children:
                self.expression(child, 'read')
            return
        self.unknown(node.token)

    fn binding_kind(self, declaration: Node) -> string:
        for binding in self.bindings:
            if binding.name == declaration.value and binding.scope == self.scope and binding.token.line == declaration.token.line and binding.token.column == declaration.token.column:
                return binding.type_name
        return ''

    fn check_exit(self, token: Token, function_name: string, returned: bool) -> None:
        for place in self.places.values():
            if place.word != 'linear' or place.ended is not None:
                continue
            let names: list[string] = []
            for signature in self.finishers.values():
                if signature.finish_parameter != '' and signature.generics.names.len() == 0:
                    for index in 0..signature.parameters.len():
                        if signature.parameters.get(index).value == signature.finish_parameter and signature.parameter_types.get(index) == place.kind:
                            names.append(signature.name)
            let layout = self.records.class_layouts.get(self.records.base(place.kind))
            if layout is ClassLayout:
                for ancestor in layout.order:
                    let owner = self.records.class_layouts.get(ancestor)
                    if owner is ClassLayout:
                        for name in owner.methods.keys():
                            let method = owner.methods.get(name)
                            if method is ClassMethod and method.signature.finish_parameter == 'self' and not names.contains(name):
                                names.append(name)
            if names.len() > 1 or place.kind.contains('[') and layout is not ClassLayout:
                self.unknown(place.declared)
                return
            let help = (names.len() == 1 ? ''.join(['Call `', names.get(0), '`, return it, or store it in another value']) :
                        ''.join(['Nothing with @finishes ends a value of ', place.kind, ', so a plain `let` fits; or return it or store it']))
            let ending = returned ? 'when this `return` leaves the function' : ''.join(['at the end of `', function_name, '`'])
            self.problem(place, returned ? token : place.declared, 'E0394', `is not finished {ending}`, help=help)

    pub fn run(self, signature: Signature) -> OwnershipResult:
        for node in signature.body:
            if self.result.issue is not None or self.result.unsupported is not None:
                return self.result
            if node.kind in ['OwnedDeclaration', 'VariableDeclaration', 'ConstantDeclaration']:
                let owned = node.kind == 'OwnedDeclaration'
                let decl = owned ? node.children.get(0) : node
                for child in decl.children:
                    self.expression(child, 'alias')
                if owned:
                    let kind = self.binding_kind(decl)
                    if (kind not in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'byte', 'char', 'string'] and
                        self.records.class_layouts.get(self.records.base(kind)) is None):
                        self.unknown(decl.token)
                        return self.result
                    self.places.set(decl.value, OwnedPlace(decl.value, kind, node.value, decl.token))
            else if node.kind == 'ReturnStatement':
                for value in node.children:
                    self.expression(value, 'return')
                self.check_exit(node.token, signature.name, true)
                return self.result
            else if node.kind == 'AssignmentExpression' and node.children.get(0).kind == 'Identifier':
                let target = node.children.get(0)
                let value = node.children.get(1)
                self.expression(value, node.token.kind in [':=', '='] ? 'alias' : 'read')
                self.use(target, 'read')
                let place = self.places.get(target.value)
                if place is OwnedPlace:
                    self.problem(place, node.token, 'E0395', `is {place.word} and cannot get another value`)
            else:
                self.expression(node, 'read')
        self.check_exit(signature.token, signature.name, false)
        return self.result

export fn analyze_owned_body(signature: Signature, bindings: list[Binding], known: list[Signature],
                            records: RecordLayouts, scope: string) -> OwnershipResult:
    let has_ownership = false
    let pending: list[Node] = []
    for node in signature.body:
        pending.append(node)
    loop pending.len() > 0:
        let node = pending.pop()
        if node is Node:
            if node.kind == 'OwnedDeclaration':
                has_ownership := true
                break
            for child in node.children:
                pending.append(child)
    if not has_ownership:
        return OwnershipResult {}
    if signature.asynchronous or signature.generics.names.len() > 0:
        return OwnershipResult { unsupported: signature.token }
    let finishers: map[string, Signature] = {}
    for callee in known:
        finishers.set(callee.name, callee)
    return StraightOwnership(finishers, bindings, scope, records).run(signature)
