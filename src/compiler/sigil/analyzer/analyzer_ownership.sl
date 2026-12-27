from lexer_core import Token
from parser_ast import Node
from analyzer_classes import ClassLayout, ClassMethod
from analyzer_purity import purity_site
from analyzer_records import RecordLayouts
from analyzer_symbols import AnalysisIssue, Binding, Signature

export record OwnershipResult:
    issue: Option[AnalysisIssue] = None
    unsupported: Option[Token] = None
    additional: list[AnalysisIssue] = []

class OwnedPlace:
    pub name: string
    pub kind: string
    pub word: string
    pub declared: Token
    pub ended: Option[Token] = None
    pub reason: string = ''
    pub held: bool = false

    fn new(name: string, kind: string, word: string, declared: Token):
        self.name = name
        self.kind = kind
        self.word = word
        self.declared = declared

class OwnershipPath:
    pub places: map[string, OwnedPlace]
    pub token: Token
    pub reason: string

    fn new(places: map[string, OwnedPlace], token: Token, reason: string):
        self.places = places
        self.token = token
        self.reason = reason

class OwnershipLoop:
    pub outer: map[string, OwnedPlace]
    pub breaks: list[OwnershipPath] = []
    pub turns: list[OwnershipPath] = []
    pub reads: map[string, Token] = {}

    fn new(outer: map[string, OwnedPlace]):
        self.outer = outer

class OwnershipWalker:
    places: map[string, OwnedPlace] = {}
    finishers: map[string, Signature]
    local_names: set[string] = {}
    loops: list[OwnershipLoop] = []
    bindings: list[Binding]
    scope: string
    records: RecordLayouts
    builtin_clone: bool
    class_memberships: set[string]
    builtin_loops: set[string]
    result: OwnershipResult = OwnershipResult {}
    additional: list[AnalysisIssue] = []

    fn new(finishers: map[string, Signature], bindings: list[Binding], scope: string, records: RecordLayouts,
           builtin_clone: bool, class_memberships: set[string], builtin_loops: set[string]):
        self.finishers = finishers
        self.bindings = bindings
        self.scope = scope
        self.records = records
        self.builtin_clone = builtin_clone
        self.class_memberships = class_memberships
        self.builtin_loops = builtin_loops

    fn unknown(self, token: Token) -> None:
        if self.result.issue is None and self.result.unsupported is None:
            self.result := OwnershipResult { unsupported: token }

    fn problem(self, place: OwnedPlace, token: Token, code: string, message: string, help: string = '', suspended: bool = false, same_exit: bool = false) -> None:
        if (self.result.issue is not None and not same_exit) or self.result.unsupported is not None:
            return
        let note = ''.join(['`', place.name, '` is declared on line ', string(place.declared.line)])
        let ended = place.ended
        if suspended:
            note := `{note}. A handler can run the code after this call twice, or never`
        else if ended is Token and place.held:
            note := `{note}. A handler can run the code after the call on line {ended.line} twice, or never`
        else if ended is Token:
            note := `{note} and {place.reason} on line {ended.line}`
        let issue = AnalysisIssue { token: token, code: code, message: ''.join(['`', place.name, '` ', message]), note: note, help: help }
        if self.result.issue is None:
            self.result := OwnershipResult { issue: issue }
        else:
            self.additional.append(issue)

    fn use(self, node: Node, position: string) -> None:
        let place = self.places.get(node.value)
        if place is not OwnedPlace:
            return
        for cycle in self.loops:
            if cycle.outer.get(place.name) is not None and cycle.reads.get(place.name) is None:
                cycle.reads.set(place.name, node.token)
        if place.held:
            self.problem(place, node.token, 'E0395', `cannot be used after {place.reason}`)
        else if place.ended is not None:
            self.problem(place, node.token, 'E0395', `was {place.reason} above`)
        else if position == 'alias':
            self.problem(place, node.token, 'E0395', `is {place.word} and cannot have a second name`,
                         help=''.join(['Use `', place.name, '` itself: this value has one name']))
        else if position == 'return':
            place.ended := node.token
            place.reason := 'returned'

    fn call(self, node: Node) -> None:
        let target = self.local_names.contains(node.value) ? None : self.finishers.get(node.value)
        if node.value == 'clone' and self.builtin_clone and target is None and not self.local_names.contains('clone') and node.children.len() == 1:
            let value = node.children.get(0)
            loop value.kind == 'Parenthesized' and value.children.len() == 1:
                value := value.children.get(0)
            if value.kind == 'Identifier':
                let place = self.places.get(value.value)
                if place is OwnedPlace:
                    self.use(value, 'read')
                    self.problem(place, node.token, 'E0395', `is {place.word} and cannot have a copy`)
                    return
        if target is None and node.value in ['Ok', 'Err'] and not self.mentions_owned(node):
            for child in node.children:
                self.expression(child, 'read')
            return
        let initial = self.snapshot(self.places)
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
                if target is not Signature or child.kind != 'Identifier':
                    self.unknown(child.token)
                    return
            if child.kind in ['NamedArgument', 'TypeArguments', 'SpreadExpression']:
                self.unknown(child.token)
                return
            self.expression(child, 'read')
        for child in node.children:
            if child.kind == 'Identifier':
                let before = initial.get(child.value)
                let after = self.places.get(child.value)
                if before is OwnedPlace and after is OwnedPlace and before.ended is None and after.ended is not None:
                    self.use(child, 'read')
        if finishing and argument is Node and self.mentions_owned(argument):
            if argument.kind != 'Identifier':
                self.unknown(argument.token)
                return
            let place = self.places.get(argument.value)
            if place is OwnedPlace and place.ended is None:
                place.ended := node.token
                place.reason := ''.join(['finished by `', node.value, '`'])

        if target is Signature and target.effects.len() > 0:
            if target.effects.len() > 1:
                self.unknown(node.token)
                return
            let performed = target.effects.get(0)
            if performed != 'Blocking':
                self.hold(node.token, ''.join(['a call that performs `', performed, '`']))

    fn hold(self, token: Token, reason: string) -> None:
        if self.result.issue is not None or self.result.unsupported is not None:
            return
        for place in self.places.values():
            if place.ended is not None:
                continue
            if place.word == 'linear':
                self.report_unfinished(place, token, `before {reason}`, suspended=true, same_exit=true)
            else:
                place.held := true
                place.ended := token
                place.reason := reason

    fn mentions_owned(self, node: Node) -> bool:
        if node.kind in ['Identifier', 'ClassMemberAccess'] and self.places.get(node.value) is not None:
            return true
        for child in node.children:
            if self.mentions_owned(child):
                return true
        return false

    fn owned_method(self, place: OwnedPlace, method: string) -> Option[Signature]:
        let layout = self.records.class_layouts.get(self.records.base(place.kind))
        if layout is ClassLayout:
            for ancestor in layout.order:
                let owner = self.records.class_layouts.get(ancestor)
                if owner is ClassLayout:
                    let candidate = owner.methods.get(method)
                    if candidate is ClassMethod:
                        return candidate.signature
        return None

    fn read_member(self, node: Node) -> None:
        self.use(node, 'read')
        if node.children.len() != 1:
            self.unknown(node.token)
            return
        let member = node.children.get(0)
        if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
            return
        if member.kind != 'CallExpression':
            self.unknown(member.token)
            return
        for child in member.children:
            if self.mentions_owned(child):
                self.unknown(child.token)
                return
            self.expression(child, 'read')
        let place = self.places.get(node.value)
        if place is not OwnedPlace:
            if self.places.len() > 0:
                self.unknown(member.token)
            return
        # These list operations do not call user code. Arguments mentioning
        # another owned place were rejected above.
        if self.records.base(place.kind) == 'list' and member.value in ['append', 'len']:
            return
        let method = self.owned_method(place, member.value)
        if method is not Signature:
            self.unknown(member.token)
            return
        if method.effects.len() > 0 or method.parameters.len() != member.children.len():
            self.unknown(member.token)
            return
        if member.value == 'clone' and self.records.has_core_method(place.kind, 'clone'):
            self.problem(place, node.token, 'E0395', `is {place.word} and cannot have a copy`)
            return
        if place.ended is None and method.finish_parameter == 'self':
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
        if node.kind == 'PerformExpression':
            let last = node.children.len() - 1
            for index in 0..last:
                self.expression(node.children.get(index), 'read')
            let operation = node.children.get(last)
            self.hold(node.token, ''.join(['`perform ', operation.value, '.', operation.children.get(0).value, '`']))
            return
        if node.kind == 'TryExpression':
            self.expression(node.children.get(0), position)
            if self.result.issue is None and self.result.unsupported is None:
                for place in self.places.values():
                    if place.ended is None:
                        self.report_unfinished(place, node.token, 'when this `try` leaves the function', same_exit=true)
            return
        if node.kind == 'Parenthesized':
            self.expression(node.children.get(0), position)
            return
        if node.kind == 'MatchExpression':
            let _ = self.match_paths(node, position=position)
            return
        if node.kind in ['TypeAnnotation', 'IntegerLiteral', 'FloatLiteral', 'CharLiteral', 'ByteLiteral',
                         'StringLiteral', 'BooleanLiteral', 'NoneLiteral', 'ComplexLiteral', 'SourceEnd']:
            return
        if node.kind in ['ListLiteral', 'TupleLiteral', 'ArrayLiteral', 'MapLiteral', 'MapEntry', 'SetLiteral']:
            if self.mentions_owned(node):
                self.unknown(node.token)
                return
            for child in node.children:
                self.expression(child, 'read')
            return
        if node.kind == 'LogicalExpression' and node.token.kind in ['AND', 'OR']:
            let left = node.children.get(0)
            let right = node.children.get(1)
            self.expression(left, 'read')
            let possible = self.snapshot(self.places)
            self.expression(right, 'read')
            let ran = self.snapshot(self.places)
            let omitted = ''.join(['when the `', node.token.value, '` does not need this operand'])
            let _ = self.merge_paths([OwnershipPath(possible, right.token, omitted),
                                      OwnershipPath(ran, right.token, 'when this operand runs')])
            return
        if node.kind in ['BinaryExpression', 'LogicalExpression', 'RangeExpression'] or node.kind == 'UnaryExpression' and node.token.kind in ['-', '+', 'NOT', '~']:
            if self.places.len() != 0 and (node.token.kind == 'IN' or node.value == 'not in') and self.class_memberships.contains(purity_site(node)):
                self.unknown(node.token)
                return
            for child in node.children:
                self.expression(child, 'read')
            return
        self.unknown(node.token)

    fn binding_kind(self, declaration: Node) -> string:
        for binding in self.bindings:
            if binding.name == declaration.value and binding.scope == self.scope and binding.token.line == declaration.token.line and binding.token.column == declaration.token.column:
                return binding.type_name
        return ''

    fn report_unfinished(self, place: OwnedPlace, token: Token, ending: string, suspended: bool = false, same_exit: bool = false) -> None:
        if place.word != 'linear':
            return
        let names: list[string] = []
        let layout = self.records.class_layouts.get(self.records.base(place.kind))
        if layout is ClassLayout:
            for ancestor in layout.order:
                let owner = self.records.class_layouts.get(ancestor)
                if owner is ClassLayout:
                    for name in owner.methods.keys():
                        let method = owner.methods.get(name)
                        if method is ClassMethod and method.signature.finish_parameter == 'self' and not names.contains(name):
                            names.append(name)
        for signature in self.finishers.values():
            if not self.local_names.contains(signature.name) and signature.finish_parameter != '' and signature.generics.names.len() == 0:
                for index in 0..signature.parameters.len():
                    if signature.parameters.get(index).value == signature.finish_parameter and signature.parameter_types.get(index) == place.kind:
                        names.append(signature.name)
        if place.kind.contains('[') and layout is not ClassLayout:
            self.unknown(place.declared)
            return
        let help = ''.join(['Nothing with @finishes ends a value of ', place.kind, ', so a plain `let` fits; or return it or store it'])
        if names.len() != 0:
            let wrapped: list[string] = []
            for name in names:
                wrapped.append(''.join(['`', name, '`']))
            let last = wrapped.pop() ?? ''
            let listed = wrapped.len() == 0 ? last : `{', '.join(wrapped)} or {last}`
            help := `Call {listed}, return it, or store it in another value`
        self.problem(place, token, 'E0394', `is not finished {ending}`, help=help, suspended=suspended, same_exit=same_exit)

    fn check_exit(self, token: Token, function_name: string, returned: bool) -> None:
        let ending = returned ? 'when this `return` leaves the function' : ''.join(['at the end of `', function_name, '`'])
        for place in self.places.values():
            if place.ended is None:
                self.report_unfinished(place, returned ? token : place.declared, ending)

    fn snapshot(self, source: map[string, OwnedPlace]) -> map[string, OwnedPlace]:
        let next: map[string, OwnedPlace] = {}
        for name in source.keys():
            let current = source.get(name)
            if current is OwnedPlace:
                let copied = OwnedPlace(name, current.kind, current.word, current.declared)
                copied.ended := current.ended
                copied.reason := current.reason
                copied.held := current.held
                next.set(name, copied)
        return next

    fn body(self, statements: list[Node], signature: Signature) -> bool:
        for node in statements:
            if self.result.issue is not None or self.result.unsupported is not None:
                return false
            if not self.statement(node, signature):
                return false
        return self.result.issue is None and self.result.unsupported is None

    fn condition_name(self, condition: Node) -> string:
        return condition.kind == 'Identifier' ? ''.join(['`', condition.value, '`']) : 'this condition'

    fn branch(self, statements: list[Node], signature: Signature, before: map[string, OwnedPlace],
              token: Token, reason: string) -> Option[OwnershipPath]:
        self.places := self.snapshot(before)
        let names = self.local_names
        let scoped: set[string] = {}
        for name in names:
            scoped.add(name)
        self.local_names := scoped
        let reaches_end = self.body(statements, signature)
        self.local_names := names
        if not reaches_end:
            return None
        let after: map[string, OwnedPlace] = {}
        for place in self.places.values():
            if before.get(place.name) is None:
                if place.ended is None:
                    self.report_unfinished(place, place.declared, 'at the end of its block')
            else:
                after.set(place.name, place)
        return OwnershipPath(after, token, reason)

    fn conditional(self, node: Node, signature: Signature) -> bool:
        let paths: list[OwnershipPath] = []
        let next = self.snapshot(self.places)
        let has_else = false
        let otherwise = 'when no condition of this `if` is true'
        for arm in node.children:
            self.places := self.snapshot(next)
            let suffix = 'when this `else` runs'
            let body = arm.children
            if arm.kind == 'ElseStatement':
                has_else := true
            else:
                let condition = arm.children.get(0)
                self.expression(condition, 'read')
                next := self.snapshot(self.places)
                let name = self.condition_name(condition)
                suffix := `when {name} is true`
                if node.children.len() == 1:
                    otherwise := `when {name} is false`
                body := arm.children.get(1).children
            let path = self.branch(body, signature, next, arm.token, suffix)
            if path is OwnershipPath:
                paths.append(path)
            if self.result.issue is not None or self.result.unsupported is not None:
                return false
        if not has_else:
            paths.append(OwnershipPath(next, node.children.get(node.children.len() - 1).token, otherwise))
        return self.merge_paths(paths)

    fn literal_result_pattern(self, node: Node) -> string:
        if node.kind == 'WildcardPattern':
            return '_'
        if node.kind == 'IdentifierPattern':
            return node.value
        if node.kind == 'ResultPattern' and node.children.len() == 1:
            let payload = self.literal_result_pattern(node.children.get(0))
            return payload == '' ? '' : `{node.value}({payload})`
        return ''

    fn match_paths(self, node: Node, signature: Option[Signature] = None, position: string = 'read') -> bool:
        let subject = node.children.get(0)
        if subject.kind == 'Identifier' and self.mentions_owned(subject):
            self.unknown(subject.token)
            return false
        self.expression(subject, 'read')
        let before = self.snapshot(self.places)
        let paths: list[OwnershipPath] = []
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let pattern = arm.children.get(0)
            if arm.children.len() != 2 or pattern.kind not in ['ResultPattern', 'WildcardPattern']:
                self.unknown(pattern.token)
                return false
            let text = self.literal_result_pattern(pattern)
            if text == '':
                self.unknown(pattern.token)
                return false
            let bound = pattern
            loop bound.kind == 'ResultPattern':
                bound := bound.children.get(0)
            if bound.kind == 'IdentifierPattern' and before.get(bound.value) is not None:
                self.unknown(pattern.token)
                return false
            let reason = ''.join(['when the match takes `', text, '`'])
            let body = arm.children.get(1)
            let names = self.local_names
            if bound.kind == 'IdentifierPattern':
                self.local_names := {}
                for name in names:
                    self.local_names.add(name)
                self.local_names.add(bound.value)
            let path: Option[OwnershipPath] = None
            if signature is Signature:
                let contents = body.kind == 'Block' ? body.children : [body]
                path := self.branch(contents, signature, before, arm.token, reason)
            else if body.kind == 'Block':
                self.unknown(body.token)
            else:
                self.places := self.snapshot(before)
                self.expression(body, position)
                path := OwnershipPath(self.snapshot(self.places), arm.token, reason)
            self.local_names := names
            if path is OwnershipPath:
                paths.append(path)
            if self.result.issue is not None or self.result.unsupported is not None:
                return false
        return self.merge_paths(paths)

    fn merge_paths(self, paths: list[OwnershipPath]) -> bool:
        if paths.len() == 0:
            return false
        self.places := self.snapshot(paths.get(0).places)
        for name in self.places.keys():
            let joined = self.places.get(name)
            if joined is not OwnedPlace:
                continue
            let open: Option[OwnershipPath] = None
            for path in paths:
                let place = path.places.get(name)
                if place is OwnedPlace:
                    if place.ended is None and open is None:
                        open := path
                    else if place.ended is not None and joined.ended is None:
                        joined.ended := place.ended
                        joined.reason := place.reason
                        joined.held := place.held
            if joined.ended is not None and open is OwnershipPath:
                self.report_unfinished(joined, open.token, open.reason)
        return self.result.issue is None and self.result.unsupported is None

    fn exit_inner_loop(self, node: Node) -> bool:
        if self.loops.len() == 0:
            self.unknown(node.token)
            return false
        let cycle = self.loops.get(self.loops.len() - 1)
        let repeats = node.kind == 'ContinueStatement'
        let reason = repeats ? 'when this `continue` runs' : 'when this `break` runs'
        let remaining: map[string, OwnedPlace] = {}
        for place in self.places.values():
            if cycle.outer.get(place.name) is None:
                if place.ended is None:
                    self.report_unfinished(place, node.token, reason)
            else:
                remaining.set(place.name, place)
        let path = OwnershipPath(self.snapshot(remaining), node.token, reason)
        if repeats:
            cycle.turns.append(path)
        else:
            cycle.breaks.append(path)
        return false

    fn repeat_loop(self, node: Node, signature: Signature) -> bool:
        let bounded = node.kind == 'ForStatement'
        let body = node.children.get(bounded ? 2 : 1).children
        let condition = bounded ? [] : node.children.get(0).children
        let first = self.snapshot(self.places)
        let cycle = OwnershipLoop(first)
        if bounded:
            let source = node.children.get(1)
            let range_syntax = source.kind == 'RangeExpression' or source.kind == 'CallExpression' and source.value == 'range'
            if not self.builtin_loops.contains(purity_site(node)) or not range_syntax and self.mentions_owned(source):
                self.unknown(source.token)
                return false
            for binding in node.children.get(0).children:
                if self.places.get(binding.value) is not None or self.finishers.get(binding.value) is not None:
                    self.unknown(binding.token)
                    return false
            self.expression(source, 'read')
        self.loops.append(cycle)
        if condition.len() != 0:
            self.expression(condition.get(0), 'read')
        let entry = self.snapshot(self.places)
        let path = self.branch(body, signature, entry, node.token, 'when a turn of the loop ends')
        let _ = self.loops.pop()
        if path is OwnershipPath:
            cycle.turns.append(path)
        if self.result.issue is not None or self.result.unsupported is not None:
            return false
        let optional = bounded or condition.len() > 0
        if optional:
            cycle.breaks.insert(0, OwnershipPath(entry, node.token, 'when the loop ends'))
        for turn in cycle.turns:
            for place in turn.places.values():
                let original = first.get(place.name)
                let ended = place.ended
                if original is not OwnedPlace or original.ended is not None or ended is not Token:
                    continue
                if not place.held:
                    let witness = OwnedPlace(place.name, place.kind, place.word, place.declared)
                    self.problem(witness, ended, 'E0395', `is {place.reason} in a loop that can run again`)
                    return false
                let read = cycle.reads.get(place.name)
                if read is Token:
                    self.problem(place, read, 'E0395', `cannot be used in the next turn of the loop after {place.reason}`)
                    return false
                if optional:
                    cycle.breaks.get(0).places.set(place.name, place)
        return self.merge_paths(cycle.breaks)

    fn statement(self, node: Node, signature: Signature) -> bool:
        if node.kind in ['OwnedDeclaration', 'VariableDeclaration', 'ConstantDeclaration']:
            let owned = node.kind == 'OwnedDeclaration'
            let decl = owned ? node.children.get(0) : node
            if self.places.get(decl.value) is not None:
                self.unknown(decl.token)
                return false
            for child in decl.children:
                self.expression(child, 'alias')
            self.local_names.add(decl.value)
            if owned:
                let kind = self.binding_kind(decl)
                if (self.records.base(kind) != 'list' and kind not in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'byte', 'char', 'string'] and
                    self.records.class_layouts.get(self.records.base(kind)) is None):
                    self.unknown(decl.token)
                    return false
                self.places.set(decl.value, OwnedPlace(decl.value, kind, node.value, decl.token))
        else if node.kind == 'ConditionalStatement':
            return self.conditional(node, signature)
        else if node.kind == 'MatchStatement':
            return self.match_paths(node, signature)
        else if node.kind in ['LoopStatement', 'ForStatement']:
            return self.repeat_loop(node, signature)
        else if node.kind in ['BreakStatement', 'ContinueStatement']:
            return self.exit_inner_loop(node)
        else if node.kind == 'ReturnStatement':
            for value in node.children:
                self.expression(value, 'return')
            self.check_exit(node.token, signature.name, true)
            return false
        else if node.kind == 'AssertStatement':
            let condition = node.children.get(0)
            self.expression(condition, 'read')
            if condition.kind == 'BooleanLiteral' and condition.value == 'false':
                return false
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
        return self.result.issue is None and self.result.unsupported is None

    pub fn run(self, signature: Signature) -> OwnershipResult:
        for parameter in signature.parameters:
            self.local_names.add(parameter.value)
        if self.body(signature.body, signature):
            self.check_exit(signature.token, signature.name, false)
        return OwnershipResult { issue: self.result.issue, unsupported: self.result.unsupported, additional: self.additional }

export fn analyze_owned_body(signature: Signature, bindings: list[Binding], known: list[Signature],
                            records: RecordLayouts, scope: string, builtin_clone: bool,
                            class_memberships: set[string], builtin_loops: set[string]) -> OwnershipResult:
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
    return OwnershipWalker(finishers, bindings, scope, records, builtin_clone, class_memberships, builtin_loops).run(signature)
