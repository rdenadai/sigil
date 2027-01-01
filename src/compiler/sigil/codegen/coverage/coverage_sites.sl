# The source map of `sigil test --cov` (SEP-122): the lines and decisions of each selected file, read
# from its parsed source. Each one has a slot in the bitmap of the run. The compiler finds a slot by the
# position of a node, so what it generates itself is never counted.
from injection_nodes import COPY_COLUMNS
from lexer_core import Token
from parser_ast import Node

# One decision: its outcomes take consecutive slots.
export record Decision:
    slot: int64
    line: int64
    column: int64
    end_column: int64
    kind: string
    labels: list[string]

export class FileSites:
    pub filename: string
    pub source: list[string]
    # The slot of each executable line.
    pub lines: map[int64, int64] = {}
    # The line slot of each statement, condition and match arm, by position.
    pub statements: map[string, int64] = {}
    pub conditions: map[string, int64] = {}
    pub arms: map[string, int64] = {}
    # By kind and position, in source order.
    pub decisions: map[string, Decision] = {}

    fn new(filename: string, source: list[string]):
        self.filename = filename
        self.source = source

export fn site_key(token: Token) -> string:
    return `{token.line}:{token.column % COPY_COLUMNS}`

export class CoveragePlan:
    pub branch: bool
    pub slots: int64 = 0
    pub files: map[string, FileSites] = {}
    # The names under which the compile units know the files.
    pub names: map[string, string] = {}

    fn new(branch: bool):
        self.branch = branch

    pub fn sites(self, unit: string) -> Option[FileSites]:
        let filename = self.names.get(unit, '')
        return filename == '' ? None : self.files.get(filename)

    # `nodes` are those of the parser, without any lowering.
    pub fn add(self, filename: string, source: list[string], nodes: list[Node]) -> None:
        let file = FileSites(filename, source)
        for node in nodes:
            self.declaration(file, node)
        self.files.set(filename, file)

    fn line(self, file: FileSites, line: int64) -> int64:
        let found = file.lines.get(line, -1)
        if found >= 0:
            return found
        let slot = self.slots
        self.slots += 1
        file.lines.set(line, slot)
        return slot

    fn decision(self, file: FileSites, kind: string, token: Token, labels: list[string]) -> None:
        let key = `{kind}:{site_key(token)}`
        if not self.branch or file.decisions.contains(key):
            return
        file.decisions.set(key, Decision { slot: self.slots, line: token.line, column: token.column % COPY_COLUMNS,
                                           end_column: token.end_column % COPY_COLUMNS, kind: kind, labels: labels })
        self.slots += labels.len()

    fn condition(self, file: FileSites, node: Node, labels: list[string]) -> None:
        file.conditions.set(site_key(node.token), self.line(file, node.token.line))
        # The literals `true` and `false` have one outcome, so they are not a decision.
        if node.kind != 'BooleanLiteral':
            self.decision(file, 'condition', node.token, labels)

    fn statement(self, file: FileSites, node: Node) -> None:
        if node.kind not in ['UnsafeBlock', 'ContractClause', 'EllipsisLiteral', 'FunctionDeclaration',
                             'MainDeclaration', 'ClassDeclaration', 'Decorator', 'ImportStatement',
                             'RecordDeclaration', 'EnumDeclaration', 'TypeAliasDeclaration', 'RefinementDeclaration']:
            file.statements.set(site_key(node.token), self.line(file, node.token.line))

    # A declaration of the module, which is also a statement when it runs at the start of the program.
    fn declaration(self, file: FileSites, node: Node) -> None:
        let subject = node
        let attributes = ['DerivedAttribute', 'ReprAttribute', 'FinishesAttribute']
        loop subject.kind in attributes or subject.kind == 'ExportDeclaration' and subject.value == 'declaration':
            subject := subject.children.get(subject.kind in attributes ? 1 : 0)
        if subject.kind in ['ConstantDeclaration', 'VariableDeclaration', 'DestructuringDeclaration',
                            'AssignmentExpression', 'DestructuringAssignment', 'CallExpression', 'IndexedCall',
                            'ClassMemberAccess', 'ReceiverMember', 'CoalesceExpression', 'SafeMemberExpression',
                            'TernaryExpression', 'UnaryExpression']:
            self.statement(file, subject)
        self.walk(file, subject, false)

    fn walk(self, file: FileSites, node: Node, in_lambda: bool) -> None:
        # Tests, contracts and types are not code of the program, and comptime code never runs in it.
        if node.kind in ['TestDeclaration', 'ContractClause', 'RecordDeclaration', 'EnumDeclaration',
                         'TypeAliasDeclaration', 'RefinementDeclaration', 'ExternDeclaration',
                         'EffectDeclaration', 'TypeAnnotation', 'ComptimeExpression', 'ImportStatement']:
            return
        if node.kind == 'Decorator' and holds_test(node):
            return
        if node.kind in ['FunctionDeclaration', 'MainDeclaration'] and is_lemma(node):
            return
        self.branches(file, node)
        let statements = node.kind in ['ElseStatement', 'UnsafeBlock'] or node.kind == 'Block' and not in_lambda
        for child in node.children:
            if statements:
                self.statement(file, child)
            self.walk(file, child, node.kind == 'LambdaExpression')

    fn branches(self, file: FileSites, node: Node) -> None:
        if node.kind in ['IfStatement', 'ElseIfStatement', 'TernaryExpression']:
            self.condition(file, node.children.get(0), ['true', 'false'])
        else if node.kind == 'LoopStatement':
            for condition in node.children.get(0).children:
                self.condition(file, condition, ['true', 'false'])
        else if node.kind == 'MatchArm':
            file.arms.set(site_key(node.token), self.line(file, node.token.line))
            if node.children.len() == 3:
                self.condition(file, node.children.get(1), ['guard true', 'guard false'])
            self.decision(file, 'arm', node.token, ['arm'])
        else if node.kind == 'ForStatement':
            self.decision(file, 'for', node.token, ['enter', 'exhausted'])
        else if node.kind == 'CoalesceExpression' or (node.kind in ['LogicalExpression', 'BinaryExpression'] and
                                                     node.token.kind in ['AND', 'OR']):
            self.decision(file, 'short', node.token, ['evaluate', 'skip'])
        else if node.kind == 'TryExpression':
            self.decision(file, 'try', node.token, ['success', 'propagate'])

fn holds_test(node: Node) -> bool:
    for child in node.children:
        if child.kind == 'TestDeclaration' or child.kind == 'Decorator' and holds_test(child):
            return true
    return false

# A lemma is a proof, which the compiler erases (SEP-055).
fn is_lemma(node: Node) -> bool:
    return node.children.len() > 0 and node.children.get(0).value.ends_with('+lemma')
