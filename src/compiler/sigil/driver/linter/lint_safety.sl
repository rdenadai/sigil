from analyzer_classes import ClassLayout, ClassMethod
from analyzer_core import ScalarAnalysis
from analyzer_records import RecordLayouts
from analyzer_symbols import Annotation
from compiler_diagnostics import Diagnostic
from lexer_core import Token
from parser_ast import Node

const FUNCTIONS = ['FunctionDeclaration', 'MainDeclaration', 'LambdaExpression', 'ClassMethod', 'ProtocolMethod']
const BRANCHES = ['IfStatement', 'ElseIfStatement', 'ElseStatement', 'LoopStatement', 'ForStatement',
                  'MatchArm', 'CatchClause', 'HandlerClause']
const WRITES_COLLECTION = ['list.append', 'list.insert', 'list.set', 'set.add', 'map.set']
const REPLACES_COLLECTION = ['remove', 'pop', 'discard', 'clear', 'set', 'replace']

fn annotation_key(kind: string, token: Token, value: string) -> string:
    return `{token.line}:{token.column}:{kind}:{value}`

fn key(node: Node) -> string:
    return annotation_key(node.kind, node.token, node.value)

fn quoted_name(text: string) -> string:
    return ''.join(['`', text, '`'])

class SafetyTypes:
    pub layouts: RecordLayouts
    pub inferred: map[string, string] = {}
    pub methods: map[string, Annotation] = {}
    pub members: map[string, string] = {}
    pub positions: map[string, list[int64]] = {}

    fn new(layouts: RecordLayouts, analysis: ScalarAnalysis):
        self.layouts = layouts
        for item in analysis.annotations:
            let position = annotation_key(item.kind, item.token, item.value)
            self.inferred.set(position, item.inferred)
            if item.reference_module == '@method':
                self.methods.set(position, item)
            else if item.reference_module == '@collection':
                self.members.set(position, `{self.layouts.base(item.reference_name)}.{item.value}`)
        for placement in analysis.call_placements:
            self.positions.set(annotation_key(placement.kind, placement.token, placement.value), placement.positions)
        for placement in analysis.specialized_calls:
            self.positions.set(annotation_key(placement.kind, placement.token, placement.value), placement.positions)

    fn object_type(self, node: Node) -> string:
        let kind = self.inferred.get(key(node), '')
        if self.layouts.base(kind) == 'Option':
            kind := self.layouts.arguments(kind).get(0, '')
        let layout = self.layouts.class_layouts.get(self.layouts.base(kind))
        if layout is not ClassLayout:
            return ''
        if ((layout.module_name == 'std.language.weak' and layout.node.value == 'Weak') or
            (layout.module_name == 'std.chrono.date' and layout.node.value == 'Date') or
            (layout.module_name == 'std.system.settings' and layout.node.value == 'Secret')):
            return ''
        return kind

fn sql_parameter(method: ClassMethod) -> int64:
    let position: int64 = 0
    for parameter in method.signature.parameters:
        if parameter.value == 'sql':
            return position
        if parameter.value != 'self':
            position += 1
    return -1

fn sql_source(types: SafetyTypes, call: Node) -> Option[Node]:
    let position = key(call)
    let annotation = types.methods.get(position)
    if annotation is not Annotation:
        return None
    let receiver = types.layouts.class_layouts.get(types.layouts.base(annotation.variant))
    let owner = types.layouts.class_layouts.get(annotation.reference_name)
    if receiver is not ClassLayout or receiver.module_name != 'std.data.sqlite' or owner is not ClassLayout:
        return None
    let method = owner.methods.get(call.value)
    if method is not ClassMethod:
        return None
    let parameter = sql_parameter(method)
    if parameter < 0:
        return None
    let placement = types.positions.get(position, [])
    let source = placement.len() == 0 ? parameter : placement.get(parameter, -1)
    if source < 0 or source >= call.children.len():
        return None
    let argument = call.children.get(source)
    return argument.kind == 'NamedArgument' ? argument.children.get(0) : argument

fn sql_finding(types: SafetyTypes, call: Node) -> Option[Diagnostic]:
    let sql = sql_source(types, call)
    if sql is not Node or sql.kind != 'StringTemplate':
        return None
    for part in sql.children:
        if part.kind != 'TemplateText':
            return Diagnostic { stage: 'lint', rule: 'sql-template', code: 'L0501',
                                message: 'this SQL has a value in its text', line: sql.token.line, column: sql.token.column,
                                note: 'a text with a quote in it can change what the statement does',
                                help: 'write `?` there, and give the value in the list after the SQL' }
    return None

record Reference:
    owner: string
    field: string
    target: string
    token: Token
    end_column: int64
    in_collection: bool
    weak_type: string

record Cycle:
    first: Reference
    second: Reference

fn reference_key(item: Reference) -> string:
    return `{item.owner}\0{item.field}\0{item.target}\0{item.weak_type}\0{item.in_collection}`

fn cycle_finding(cycle: Cycle) -> Diagnostic:
    let first = cycle.first
    let second = cycle.second
    let changed = second.in_collection and not first.in_collection ? first : second
    let field = quoted_name(changed.field)
    let weak = quoted_name(`Weak[{changed.weak_type}]`)
    let weak_value = quoted_name(`Weak({changed.target})`)
    let weak_assignment = quoted_name(`{changed.owner}.{changed.field} := Weak({changed.target})`)
    let help = (changed.in_collection ? `Let {field} hold values of the type {weak}, and add {weak_value}` :
                `Give {field} the type {weak}, and write {weak_assignment}`)
    let owner = quoted_name(second.owner)
    let target = quoted_name(second.target)
    let message = (second.owner == second.target ? `{owner} refers to itself, so it is never freed` :
                   `{owner} and {target} refer to each other, so neither is ever freed`)
    return Diagnostic { stage: 'lint', rule: 'reference-cycle', code: 'L0502', message: message,
                        line: second.token.line, column: second.token.column, end_column: second.end_column,
                        help: help }

fn chain(place: Node) -> list[Node]:
    let members: list[Node] = []
    let current = place
    loop current.kind == 'ClassMemberAccess' and current.children.len() > 0:
        current := current.children.get(0)
        if current.kind not in ['CallExpression', 'ClassMemberAccess']:
            break
        members.append(current)
    return members

class ReferenceRules:
    types: SafetyTypes
    known: list[Reference] = []
    pub cycles: list[Cycle] = []

    fn new(types: SafetyTypes):
        self.types = types

    fn forget(self, names: list[string]) -> None:
        let kept: list[Reference] = []
        for reference in self.known:
            if reference.owner not in names and reference.target not in names:
                kept.append(reference)
        self.known := kept

    fn replace_field(self, owner: string, field: string) -> None:
        let kept: list[Reference] = []
        let ended: set[string] = {}
        for reference in self.known:
            if reference.owner == owner and reference.field == field:
                ended.add(reference_key(reference))
            else:
                kept.append(reference)
        if ended.len() == 0:
            return
        self.known := kept
        let cycles: list[Cycle] = []
        for cycle in self.cycles:
            if not ended.contains(reference_key(cycle.first)) and not ended.contains(reference_key(cycle.second)):
                cycles.append(cycle)
        self.cycles := cycles

    fn refer(self, place: Node, field: Node, value: Node, in_collection: bool) -> None:
        if value.kind != 'Identifier':
            return
        let held = self.types.object_type(value)
        if held == '':
            return
        let declared = in_collection ? '' : self.types.object_type(field)
        let weak = self.types.layouts.shown(declared == '' ? held : declared, source_types=true)
        let reference = Reference { owner: place.value, field: field.value, target: value.value,
                                    token: place.token,
                                    end_column: place.token.line == field.token.line ? field.token.end_column : 0,
                                    in_collection: in_collection, weak_type: weak }
        let identity = reference_key(reference)
        let known = false
        for existing in self.known:
            if reference_key(existing) == identity:
                known := true
        if not known:
            self.known.append(reference)
        for existing in self.known:
            if existing.owner == reference.target and existing.target == reference.owner:
                self.cycles.append(Cycle { first: existing, second: reference })
                return

    fn assign(self, node: Node) -> None:
        let place = node.children.get(0)
        let value = node.children.get(1)
        self.visit(value)
        if place.kind == 'Identifier':
            self.forget([place.value])
        else:
            let members = chain(place)
            if members.len() == 1 and members.get(0).kind == 'ClassMemberAccess':
                let field = members.get(0)
                self.replace_field(place.value, field.value)
                self.refer(place, field, value, in_collection=false)
            else:
                self.visit(place)

    fn member(self, node: Node) -> None:
        let members = chain(node)
        if members.len() == 0:
            self.visit_all(node.children)
            return
        self.visit_all(members.get(members.len() - 1).children)
        if members.len() != 2 or members.get(1).kind != 'CallExpression':
            return
        let field = members.get(0)
        let call = members.get(1)
        if call.value in REPLACES_COLLECTION:
            self.replace_field(node.value, field.value)
        if self.types.members.get(key(call), '') in WRITES_COLLECTION:
            for argument in call.children:
                self.refer(node, field, argument, in_collection=true)

    fn branch(self, node: Node) -> None:
        let before: set[string] = {}
        for reference in self.known:
            before.add(reference_key(reference))
        # ForBindings is the first child of a for loop. Visiting its patterns
        # forgets shadowed owners and targets before the iterable and body.
        self.visit_all(node.children)
        let kept: list[Reference] = []
        for reference in self.known:
            if before.contains(reference_key(reference)):
                kept.append(reference)
        self.known := kept

    fn visit_all(self, nodes: list[Node]) -> None:
        for node in nodes:
            self.visit(node)

    fn visit(self, node: Node) -> None:
        let kind = node.kind
        if kind in FUNCTIONS:
            return
        if kind in BRANCHES:
            self.branch(node)
        else if kind == 'AssignmentExpression' and node.children.len() == 2:
            self.assign(node)
        else if kind == 'ClassMemberAccess':
            self.member(node)
        else:
            self.visit_all(node.children)
            if kind in ['VariableDeclaration', 'ConstantDeclaration', 'IdentifierPattern', 'BindingPattern', 'RestPattern', 'ShorthandPattern']:
                self.forget([node.value])

    pub fn analyze(self, entry: Node) -> None:
        self.visit_all(entry.children)

export fn safety_findings(program: list[Node], analysis: ScalarAnalysis) -> list[Diagnostic]:
    let types = SafetyTypes(analysis.records, analysis)
    let pending: list[Node] = [...program]
    let findings: list[Diagnostic] = []
    let cycle_locations: set[string] = {}
    loop pending.len() > 0:
        let node = pending.remove(pending.len() - 1)
        if node.kind == 'CallExpression':
            let issue = sql_finding(types, node)
            if issue is Diagnostic:
                findings.append(issue)
        else if node.kind in FUNCTIONS:
            let rule = ReferenceRules(types)
            rule.analyze(node)
            for cycle in rule.cycles:
                let issue = cycle_finding(cycle)
                if cycle_locations.add(`{issue.line}:{issue.column}`):
                    findings.append(issue)
        for child in node.children:
            pending.append(child)
    return findings
