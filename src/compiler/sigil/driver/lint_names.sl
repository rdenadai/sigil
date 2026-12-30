from analyzer_symbols import Annotation
from compiler_diagnostics import Diagnostic
from lexer_core import Token
from parser_ast import Node, absent_location

const UNUSED_VARIABLE = 'unused-variable'
const UNUSED_IMPORT = 'unused-import'
const UNUSED_ALIAS = 'unused-alias'
const SHADOWED_VARIABLE = 'shadowed-variable'
const DECLARATIONS = ['VariableDeclaration', 'ConstantDeclaration']
const FUNCTIONS = ['FunctionDeclaration', 'MainDeclaration', 'LambdaExpression',
                   'ClassMethod', 'ProtocolMethod', 'ExternDeclaration']
const READS = ['Identifier', 'CallExpression', 'ClassMemberAccess', 'TypeAnnotation',
               'RecordLiteral', 'OperationReference', 'BareStructPattern', 'StructPattern']

record NameBinding:
    name: string
    token: Token
    rule: string
    span: string
    label: string
    used: bool = false

fn location_key(token: Token) -> string:
    return `{token.line}:{token.column}`

fn quoted_name(text: string) -> string:
    return ''.join(['`', text, '`'])

class NameRules:
    lines: list[string]
    variants: set[string]
    scopes: list[map[string, list[int64]]] = []
    bindings: list[NameBinding] = []
    pub findings: list[Diagnostic] = []

    fn new(lines: list[string], variants: set[string]):
        self.lines = lines
        self.variants = variants

    fn open_scope(self) -> None:
        self.scopes.append({})

    fn report(self, rule: string, code: string, message: string, token: Token, span: string, note: string = '') -> None:
        let column = token.column
        let end: int64 = 0
        if token.line > 0 and token.line <= self.lines.len() and column > 0:
            let line = self.lines.get(token.line - 1)
            if column - 1 <= line.len():
                let offset = line.slice(column - 1, line.len()).find(span)
                if offset is int64:
                    column += offset
                    end := column + span.len()
        self.findings.append(Diagnostic { stage: 'lint', rule: rule, code: code, message: message,
                                           line: token.line, column: column, end_column: end, note: note })

    fn unused(self, item: NameBinding) -> None:
        let label = quoted_name(item.label)
        if item.rule == UNUSED_IMPORT:
            self.report(UNUSED_IMPORT, 'L0002', `unused import {label}`, item.token, item.span)
        else if item.rule == UNUSED_ALIAS:
            self.report(UNUSED_ALIAS, 'L0006', `unused type alias {label}`, item.token, item.span)
        else:
            self.report(UNUSED_VARIABLE, 'L0001', `unused variable {label}`, item.token, item.span)

    fn close_scope(self) -> None:
        let scope = self.scopes.pop()
        if scope is map[string, list[int64]]:
            for indices in scope.values():
                for index in indices:
                    let item = self.bindings.get(index)
                    if item.rule != '' and not item.used and not item.name.starts_with('_'):
                        self.unused(item)

    fn shadow(self, name: string, token: Token) -> None:
        let depth = self.scopes.len() - 1
        loop depth > 1:
            depth -= 1
            let indices = self.scopes.get(depth).get(name, [])
            if indices.len() > 0:
                let other = self.bindings.get(indices.get(indices.len() - 1))
                let note = other.token.line == 0 ? '' : `the shadowed binding is on line {other.token.line}`
                self.report(SHADOWED_VARIABLE, 'L0004', `{quoted_name(name)} shadows a binding from an enclosing scope`,
                            token, name, note=note)
                return

    fn bind(self, name: string, token: Token, rule: string = '', span: string = '', label: string = '') -> None:
        if name == '':
            return
        if rule == UNUSED_VARIABLE and not name.starts_with('_'):
            self.shadow(name, token)
        let scope = self.scopes.get(self.scopes.len() - 1)
        let indices = scope.get(name, [])
        indices.append(self.bindings.len())
        scope.set(name, indices)
        self.bindings.append(NameBinding { name: name, token: token, rule: rule,
                                           span: span == '' ? name : span, label: label == '' ? name : label })

    fn reference(self, name: string) -> None:
        for component in name.split('.'):
            let depth = self.scopes.len()
            loop depth > 0:
                depth -= 1
                let indices = self.scopes.get(depth).get(component, [])
                if indices.len() > 0:
                    for index in indices:
                        let item = self.bindings.get(index)
                        if not item.used:
                            self.bindings.set(index, NameBinding { ...item, used: true })
                    break

    fn imports(self, node: Node) -> None:
        if node.token.kind == 'IMPORT':
            let binding = node.children.len() > 0 ? node.children.get(0).value : node.value.split('.').get(0)
            self.bind(binding, node.token, UNUSED_IMPORT, span=node.value, label=node.value)
        else:
            for item in node.children:
                let binding = item.children.len() > 0 ? item.children.get(0).value : item.value
                self.bind(binding, item.token, UNUSED_IMPORT, span=item.value)

    fn statements(self, nodes: list[Node]) -> None:
        for child in nodes:
            self.walk(child)

    fn block(self, nodes: list[Node]) -> None:
        self.open_scope()
        self.statements(nodes)
        self.close_scope()

    fn match_arm(self, node: Node) -> None:
        self.open_scope()
        self.pattern(node.children.get(0))
        for index in 1..node.children.len():
            self.walk(node.children.get(index))
        self.close_scope()

    fn catch_body(self, node: Node) -> None:
        self.open_scope()
        if node.children.len() == 2:
            self.pattern(node.children.get(0))
        self.statements(node.children.get(node.children.len() - 1).children)
        self.close_scope()

    fn loop_body(self, node: Node) -> None:
        self.walk(node.children.get(1))
        self.open_scope()
        for target in node.children.get(0).children:
            self.pattern(target)
        self.statements(node.children.get(2).children)
        self.close_scope()

    fn handler(self, node: Node) -> None:
        let count = node.children.len()
        self.walk(node.children.get(count - 2))
        self.open_scope()
        for argument in node.children.get(count - 1).children:
            self.bind(argument.value, absent_location(argument.token))
        for index in 0..(count - 2):
            self.walk(node.children.get(index))
        self.close_scope()

    fn member(self, node: Node) -> None:
        for child in node.children:
            if node.kind == 'ClassMemberAccess' and child.kind in ['ClassMemberAccess', 'CallExpression']:
                self.member(child)
            else:
                self.walk(child)

    fn function(self, node: Node) -> None:
        let parameters: list[Node] = []
        let body = node.children
        if node.children.len() > 0 and node.children.get(0).kind == 'Parameters':
            parameters := node.children.get(0).children
            body := []
            for child in node.children:
                if child.kind == 'Block':
                    body := child.children
                else:
                    self.walk(child)
        self.open_scope()
        for argument in parameters:
            self.bind(argument.value, absent_location(argument.token))
        self.open_scope()
        self.bind('result', absent_location(node.token))
        for child in body:
            if child.kind == 'ContractClause':
                self.walk(child)
        self.close_scope()
        self.open_scope()
        for child in body:
            if child.kind != 'ContractClause':
                self.walk(child)
        self.close_scope()
        self.close_scope()

    fn record_body(self, node: Node) -> None:
        self.open_scope()
        for child in node.children:
            if child.kind != 'ContractClause':
                self.walk(child)
        for field in node.children:
            if field.kind == 'RecordField':
                self.bind(field.value, absent_location(field.token))
        for child in node.children:
            if child.kind == 'ContractClause':
                self.walk(child)
        self.close_scope()

    fn refinement(self, node: Node) -> None:
        self.walk(node.children.get(0))
        self.open_scope()
        self.bind('value', absent_location(node.token))
        self.walk(node.children.get(1))
        self.close_scope()

    fn pattern_reads(self, node: Node, assignment: bool = false) -> None:
        # Assignment patterns refer to existing bindings, unlike patterns that introduce names.
        if assignment and node.kind in ['IdentifierPattern', 'ShorthandPattern', 'BindingPattern', 'RestPattern']:
            if node.value != '_':
                self.reference(node.value)
        else if node.kind in READS or (node.kind == 'IdentifierPattern' and self.variants.contains(location_key(node.token))):
            self.reference(node.value)
        for child in node.children:
            self.pattern_reads(child, assignment=assignment)

    fn pattern(self, node: Node, rule: string = UNUSED_VARIABLE) -> None:
        if node.kind in ['IdentifierPattern', 'Identifier', 'ShorthandPattern', 'BindingPattern', 'RestPattern']:
            for child in node.children:
                self.pattern(child, rule=rule)
            if node.kind == 'IdentifierPattern' and self.variants.contains(location_key(node.token)):
                self.reference(node.value)
            else if node.value != '_':
                self.bind(node.value, node.token, rule)
        else if node.kind == 'OrPattern':
            self.pattern(node.children.get(0), rule=rule)
            for index in 1..node.children.len():
                self.pattern_reads(node.children.get(index))
        else:
            if node.kind in READS:
                self.reference(node.value)
            for child in node.children:
                self.pattern(child, rule=rule)

    fn walk(self, node: Node, exported: bool = false) -> None:
        let kind = node.kind
        if kind in DECLARATIONS:
            self.statements(node.children)
            self.bind(node.value, node.token, exported ? '' : UNUSED_VARIABLE)
        else if kind == 'DestructuringDeclaration':
            self.walk(node.children.get(0))
            self.pattern(node.children.get(1), rule=exported ? '' : UNUSED_VARIABLE)
        else if kind == 'ExportDeclaration':
            for child in node.children:
                self.walk(child, exported=true)
        else if kind == 'ImportStatement':
            self.imports(node)
        else if kind in FUNCTIONS:
            self.function(node)
        else if kind == 'UnsafeBlock':
            # An unsafe block opens no scope.
            self.statements(node.children)
        else if kind in ['Block', 'ElseStatement', 'FinallyClause']:
            self.block(node.children)
        else if kind == 'ForStatement':
            self.loop_body(node)
        else if kind == 'MatchArm':
            self.match_arm(node)
        else if kind == 'CatchClause':
            self.catch_body(node)
        else if kind == 'HandlerClause':
            self.handler(node)
        else if kind == 'RecordDeclaration':
            self.record_body(node)
        else if kind == 'RefinementDeclaration':
            self.refinement(node)
        else if kind == 'AssignmentExpression' and node.token.value in ['=', ':='] and node.children.get(0).kind == 'Identifier':
            self.walk(node.children.get(1))
        else if kind == 'DestructuringAssignment':
            self.walk(node.children.get(0))
            self.pattern_reads(node.children.get(1), assignment=true)
        else if kind == 'ClassMemberAccess':
            self.reference(node.value)
            self.member(node)
        else if kind in ['SafeMemberExpression', 'ReceiverMember']:
            self.walk(node.children.get(0))
            self.member(node.children.get(1))
        else if kind == 'AssertMatchesCall':
            self.walk(node.children.get(0))
            self.pattern_reads(node.children.get(1))
        else:
            if kind in READS:
                self.reference(node.value)
            self.statements(node.children)

    pub fn collect(self, program: list[Node]) -> None:
        self.open_scope()
        # A type alias is visible before its declaration.
        for statement in program:
            let exported = statement.kind == 'ExportDeclaration' and statement.value == 'declaration'
            let node = exported ? statement.children.get(0) : statement
            if node.kind == 'TypeAliasDeclaration':
                self.bind(node.value, node.token, exported ? '' : UNUSED_ALIAS)
        self.statements(program)
        self.close_scope()

export fn name_findings(program: list[Node], lines: list[string], annotations: list[Annotation]) -> list[Diagnostic]:
    let variants: set[string] = {}
    for item in annotations:
        if item.kind == 'IdentifierPattern' and item.variant != '':
            variants.add(location_key(item.token))
    let rules = NameRules(lines, variants)
    rules.collect(program)
    return rules.findings
