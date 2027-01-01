from parser_ast import Node
from lexer_core import Token
from analyzer_symbols import AnalysisIssue, GenericParameters, Signature

export class ClassField:
    pub node: Node
    pub kind: string
    pub initialized: bool
    pub constant: bool
    pub public: bool
    pub eager: bool = false
    pub initializer_effects: set[string] = {}
    pub qualified_name: string = ''

    fn new(node: Node, kind: string, initialized: bool, constant: bool, public: bool):
        self.node = node
        self.kind = kind
        self.initialized = initialized
        self.constant = constant
        self.public = public

export class ClassMethod:
    pub node: Node
    pub signature: Signature
    pub is_static: bool
    pub public: bool
    pub explicit_self: bool
    pub synthetic: bool = false
    pub is_abstract: bool = false
    pub derived: string = ''
    pub available: bool = true

    fn new(node: Node, signature: Signature, is_static: bool, public: bool, explicit_self: bool):
        self.node = node
        self.signature = signature
        self.is_static = is_static
        self.public = public
        self.explicit_self = explicit_self

export class ClassLayout:
    pub node: Node
    pub name: string
    pub module_name: string = ''
    pub generics: GenericParameters = GenericParameters()
    pub self_kind: string = ''
    pub is_abstract: bool = false
    pub base_types: list[string] = []
    pub bases: list[string] = []
    pub order: list[string] = []
    pub fields: map[string, ClassField] = {}
    pub static_fields: map[string, ClassField] = {}
    pub methods: map[string, ClassMethod] = {}
    pub precondition_owners: map[string, string] = {}
    pub derived_fields: list[string] = []
    pub ready: bool = false
    pub resolving: bool = false
    pub constructors_ready: bool = false

    fn new(node: Node, name: string):
        self.node = node
        self.name = name

export fn first_method_precondition(signature: Signature) -> Option[Node]:
    for part in signature.body:
        if part.kind != 'ContractClause':
            break
        if part.value == 'requires':
            return part
    return None

export fn has_method_postcondition(signature: Signature) -> bool:
    for part in signature.body:
        if part.kind != 'ContractClause':
            break
        if part.value == 'ensures':
            return true
    return false

export class StaticTarget:
    pub layout: ClassLayout
    pub member: Node

    fn new(layout: ClassLayout, member: Node):
        self.layout = layout
        self.member = member

export record ClassDispatch:
    name: string
    start: int64

export record StaticRoot:
    name: string
    token: Token

# Track dependencies by declaration. Module statements are the only roots
# that can execute before module initialization completes.
export class StaticInitialization:
    pub fields: map[string, ClassField] = {}
    pub roots: list[StaticRoot] = []
    pub dependencies: map[string, list[string]] = {}
    pub context: string = ''

    pub fn depend(self, target: string) -> None:
        if self.context == '' or self.fields.len() == 0:
            return
        let targets = self.dependencies.get(self.context, [])
        if not targets.contains(target):
            targets.append(target)
            self.dependencies.set(self.context, targets)

export fn mentions_array_type(node: Node) -> bool:
    if node.kind == 'TypeAnnotation' and node.value == 'ARRAY':
        return true
    for child in node.children:
        if mentions_array_type(child):
            return true
    return false

export fn eager_static_value(node: Node) -> bool:
    if node.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'ByteLiteral', 'CharLiteral',
                         'ComplexLiteral', 'StringLiteral', 'NoneLiteral', 'ListLiteral', 'TupleLiteral', 'MapLiteral', 'MapEntry', 'SetLiteral', 'UnaryExpression']:
        return false
    for child in node.children:
        if not eager_static_value(child):
            return false
    return true

export fn class_modifier(node: Node, flag: string) -> bool:
    let index = node.kind in ['ClassMethod', 'ProtocolMethod'] ? 0 : node.children.len() - 1
    for modifier in node.children.get(index).children:
        if modifier.value == flag:
            return true
    return false

export fn merge_class_orders(sequences: list[list[string]]) -> Option[list[string]]:
    let heads: list[int64] = []
    for _ in sequences:
        heads.append(0)
    let order: list[string] = []
    loop:
        let remaining = false
        let candidate = ''
        for i in 0..sequences.len():
            let sequence = sequences.get(i)
            let head = heads.get(i)
            if head == sequence.len():
                continue
            remaining := true
            let name = sequence.get(head)
            let reachable = true
            for j in 0..sequences.len():
                let other = sequences.get(j)
                let tail = heads.get(j) + 1
                if tail >= other.len():
                    continue
                for position in tail..other.len():
                    if other.get(position) == name:
                        reachable := false
            if reachable:
                candidate := name
                break
        if not remaining:
            return order
        if candidate == '':
            return None
        order.append(candidate)
        for i in 0..sequences.len():
            let head = heads.get(i)
            let sequence = sequences.get(i)
            if head < sequence.len() and sequence.get(head) == candidate:
                heads.set(i, head + 1)

# src/analyzer/classes/unset_fields.py. Dynamic dispatch during base
# construction uses the final object's MRO, including imported bases.
export class Construction:
    target: ClassLayout
    order: list[ClassLayout] = []
    fields: list[string] = []
    owners: map[string, ClassLayout] = {}
    ready: set[string] = {}
    entered: set[string] = {}
    visiting: set[string] = {}
    reported: set[string] = {}
    pub seen: set[string] = {}
    issues: list[AnalysisIssue] = []
    owner: int64 = 0
    method_owner: int64 = 0
    site: Token
    anchor: Token
    method: string = ''
    called: string = ''
    initializer: string = ''
    reachable: bool = true
    exits: list[set[string]] = []

    fn new(target: ClassLayout, classes: map[string, ClassLayout], anchor: Token, site: Token):
        self.target = target
        self.anchor = anchor
        self.site = site
        for name in target.order:
            let base = classes.get(name)
            if base is ClassLayout:
                self.order.append(base)
        let count = self.order.len()
        loop count > 0:
            count -= 1
            let base = self.order.get(count)
            for field in base.fields.keys():
                if not self.owners.contains(field):
                    self.fields.append(field)
                self.owners.set(field, base)

    pub fn follow(self) -> list[AnalysisIssue]:
        let method = self.target.methods.get('new')
        if method is ClassMethod and not method.synthetic and method.signature.body.len() > 0:
            let first = method.signature.body.get(0)
            if first.kind == 'CallExpression' and first.value == 'super':
                self.anchor := first.token
        for name in self.fields:
            let holder = self.owners.get(name)
            if holder is not ClassLayout:
                continue
            let field = holder.fields.get(name)
            if field is not ClassField:
                continue
            if field.initialized:
                for index in 0..self.order.len():
                    if self.order.get(index) is holder:
                        self.owner := index
                self.initializer := name
                self.run_all(field.node.children)
                self.initializer := ''
            if field.initialized or field.kind.starts_with('Option['):
                self.ready.add(name)
        self.constructors(0)
        return self.issues

    fn constructors(self, start: int64) -> None:
        let previous = self.owner
        for index in start..self.order.len():
            let layout = self.order.get(index)
            if not self.reachable or self.ready.len() == self.fields.len():
                break
            if not self.entered.add(layout.name):
                continue
            let constructor = layout.methods.get('new')
            if constructor is not ClassMethod or constructor.synthetic:
                continue
            let body = constructor.signature.body
            self.owner := index
            let saved = self.exits
            self.exits := []
            if index == 0 and (body.len() == 0 or body.get(0).kind != 'CallExpression' or body.get(0).value != 'super'):
                self.constructors(1)
            self.run_all(body)
            self.merge_paths(self.exits)
            self.exits := saved
        self.owner := previous

    fn snapshot(self) -> set[string]:
        let result: set[string] = {}
        for name in self.ready:
            result.add(name)
        return result

    fn merge_paths(self, paths: list[set[string]]) -> None:
        if self.reachable:
            paths.append(self.ready)
        self.reachable := paths.len() != 0
        self.ready := {}
        if not self.reachable:
            return
        for field in self.fields:
            let present = true
            for path in paths:
                present := present and path.contains(field)
            if present:
                self.ready.add(field)

    fn problem(self, token: Token, action: string, field: string = '', pattern: bool = false) -> None:
        let missing = field
        if missing == '':
            for name in self.fields:
                if not self.ready.contains(name):
                    missing := name
                    break
        if missing == '' or self.ready.contains(missing):
            return
        let owner = self.order.get(self.owner)
        let own = owner is self.target
        let use = self.called == '' ? token : self.site
        let implementation = self.method == '' ? owner : self.order.get(self.method_owner)
        let key = `{owner.name}:{use.line}:{use.column}/{implementation.name}:{token.line}:{token.column}`
        if not self.seen.add(key):
            return
        let at = own ? use : self.anchor
        if not self.reported.add(`{at.line}:{at.column}`):
            return
        if pattern and own and self.called == '' and self.initializer == '':
            self.issues.append(AnalysisIssue { token: token, code: 'E0367',
                message: `Field '{field}' read before constructor initialization` })
            return
        let prefix = self.initializer == '' ? `The constructor of '{owner.node.value}'` : `The initializer of '{self.initializer}'`
        let method = self.method
        if self.called != '':
            prefix := `{prefix} calls '{self.called}', which`
            if method != self.called:
                prefix := `{prefix} reaches '{method}', which`
        let suffix = own ? '' : ` of '{self.target.node.value}'`
        let message = `{prefix} {action} field '{missing}'{suffix} before it has a value`
        if action in ['captures', 'uses']:
            let what = action == 'captures' ? 'captures `self`' : 'uses `self` as a value'
            message := `{prefix} {what} before field '{missing}'{suffix} has one`
        let advice = `Set '{missing}' before this, or give it an initializer`
        if self.initializer != '':
            advice := own ? `Set '{self.initializer}' in the constructor, after '{missing}'` :
                       `The initializers of the bases run first, so set '{self.initializer}' in a constructor`
        else if not own:
            advice := `Give '{missing}' an initializer: the constructors of the bases run before that of '{self.target.node.value}'`
        let note = own and method == '' ? '' : ''.join(['The use of `self` is on line ', string(token.line)])
        self.issues.append(AnalysisIssue { token: Token { ...at, end_column: 0 }, code: 'E0367',
                                          message: message, note: note, help: advice })

    fn dispatch(self, node: Node, member: Node) -> None:
        let origin = self.method == '' ? self.owner : self.method_owner
        let start = node.value == 'super' ? origin + 1 : 0
        for index in start..self.order.len():
            let layout = self.order.get(index)
            let method = layout.methods.get(member.value)
            if method is not ClassMethod:
                continue
            if method.is_static:
                return
            if member.kind != 'CallExpression':
                self.problem(node.token, 'uses')
                return
            let key = `{layout.name}.{member.value}`
            if not self.visiting.add(key):
                return
            let outer = self.called
            let previous = self.method
            let saved_owner = self.method_owner
            self.method_owner := index
            let state = self.snapshot()
            let saved = self.exits
            self.exits := []
            if outer == '':
                self.site := node.token
                self.called := member.value
            self.method := member.value
            self.run_all(method.signature.body)
            self.ready := state
            self.exits := saved
            self.reachable := true
            self.called := outer
            self.method := previous
            self.method_owner := saved_owner
            self.visiting.remove(key)
            return
        if self.owners.contains(member.value):
            self.problem(node.token, 'reads', member.value)

    fn captures(self, node: Node) -> bool:
        if node.kind in ['Identifier', 'ClassMemberAccess'] and node.value in ['self', 'super']:
            return true
        for child in node.children:
            if self.captures(child):
                return true
        return false

    fn run_all(self, nodes: list[Node]) -> None:
        for node in nodes:
            if not self.reachable or self.ready.len() == self.fields.len():
                return
            self.run(node)

    fn run(self, node: Node) -> None:
        if not self.reachable or self.ready.len() == self.fields.len():
            return
        let kind = node.kind
        let parts = node.children
        if kind == 'Identifier' and node.value == 'self':
            self.problem(node.token, 'uses')
        else if kind in ['FunctionDeclaration', 'LambdaExpression']:
            if self.captures(node):
                self.problem(node.token, 'captures')
        else if kind == 'TypeTest' and parts.len() > 0 and parts.get(0).value == 'self':
            return
        else if kind == 'ClassMemberAccess' and node.value in ['self', 'super'] and parts.len() > 0:
            let member = parts.get(0)
            if member.kind == 'CallExpression':
                self.run_all(member.children)
            self.dispatch(node, member)
            if member.kind != 'CallExpression':
                self.run_all(member.children)
        else if kind == 'AssignmentExpression' and parts.len() > 1:
            let target = parts.get(0)
            self.run(parts.get(1))
            if target.kind == 'ClassMemberAccess' and target.value == 'self' and target.children.len() > 0:
                let member = target.children.get(0)
                if member.children.len() == 0 and member.kind != 'CallExpression' and self.owners.contains(member.value):
                    if self.method != '':
                        self.problem(node.token, 'replaces', member.value)
                    self.ready.add(member.value)
                    return
            self.run(target)
        else if kind == 'ReturnStatement':
            if self.method != '' or parts.len() != 1 or parts.get(0).value != 'self':
                self.run_all(parts)
            self.exits.append(self.snapshot())
            self.reachable := false
        else if kind in ['AbortExpression', 'BreakStatement', 'ContinueStatement']:
            self.run_all(parts)
            self.reachable := false
        else if kind in ['ForStatement', 'LoopStatement']:
            let state = self.snapshot()
            self.run_all(parts)
            self.ready := state
            self.reachable := true
        else if kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
            self.subject(parts.get(0), [parts.get(1)])
        else if kind in ['ConditionalStatement', 'TernaryExpression', 'MatchStatement', 'MatchExpression', 'TryStatement']:
            self.branches(node)
        else if kind in ['LogicalExpression', 'ChainedComparisonExpression', 'CoalesceExpression', 'SafeMemberExpression', 'HandleExpression'] and parts.len() > 0:
            self.run(parts.get(0))
            let state = self.snapshot()
            let reachable = self.reachable
            for index in 1..parts.len():
                self.run(parts.get(index))
            self.ready := state
            self.reachable := reachable
        else:
            self.run_all(parts)
            if kind == 'CallExpression' and node.value == 'super' and self.method == '':
                self.constructors(self.owner + 1)

    fn subject(self, value: Node, patterns: list[Node]) -> None:
        if value.kind != 'Identifier' or value.value != 'self':
            self.run(value)
            return
        for pattern in patterns:
            if pattern.kind != 'StructPattern':
                self.problem(value.token, 'uses')
                return
        for pattern in patterns:
            for field in pattern.children:
                if self.owners.contains(field.value):
                    self.problem(field.token, 'reads', field.value, pattern=true)

    fn branches(self, node: Node) -> None:
        let paths: list[set[string]] = []
        let first = node.kind in ['ConditionalStatement', 'TryStatement'] ? 0 : 1
        if node.kind in ['MatchStatement', 'MatchExpression']:
            let patterns: list[Node] = []
            for index in 1..node.children.len():
                patterns.append(node.children.get(index).children.get(0))
            self.subject(node.children.get(0), patterns)
        else if first == 1:
            self.run(node.children.get(0))
        let state = self.snapshot()
        let fallback = node.kind == 'ConditionalStatement'
        let cleanup: Option[Node] = None
        for index in first..node.children.len():
            let branch = node.children.get(index)
            if branch.kind == 'FinallyClause':
                cleanup := branch
                continue
            if branch.kind == 'ElseStatement':
                fallback := false
            self.ready := state
            self.ready := self.snapshot()
            self.reachable := true
            self.run(branch)
            if self.reachable:
                paths.append(self.ready)
        self.ready := state
        self.reachable := fallback
        self.merge_paths(paths)
        if cleanup is Node:
            let merged = self.ready
            let reachable = self.reachable
            self.ready := state
            self.reachable := true
            self.run_all(cleanup.children)
            for name in self.ready:
                merged.add(name)
            self.ready := merged
            self.reachable := reachable and self.reachable
