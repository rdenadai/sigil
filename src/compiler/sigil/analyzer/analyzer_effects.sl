from analyzer_symbols import Signature
from parser_ast import Node

export fn callable_effects(kind: string) -> list[string]:
    let bracket = kind.find('[') ?? kind.len()
    let family = kind.slice(0, bracket)
    let suffix = family.find('!')
    return suffix is int64 ? family.slice(suffix + 1, bracket).split('|') : []

export fn callable_effect_family(family: string, required: list[string]) -> string:
    if required.len() == 0:
        return family
    let ordered = required.clone()
    ordered.sort()
    return `{family}!{'|'.join(ordered)}`

export class EffectOperations:
    pub name: string
    pub canonical: string
    pub operations: map[string, Signature] = {}

    fn new(name: string, canonical: string):
        self.name = name
        self.canonical = canonical

export class HandlerCoverage:
    pub operations: map[string, set[string]] = {}

    pub fn add(self, effect_name: string, operation: string) -> bool:
        let previous = self.operations.get(effect_name)
        let names: set[string] = {}
        if previous is not None:
            for name in previous ?? {}:
                names.add(name)
        if names.contains(operation):
            return false
        names.add(operation)
        self.operations.set(effect_name, names)
        return true


# Single-shot clauses can execute statements before a tail resume. A tagged
# return keeps ordinary scope and exit handling for each conditional branch.
export fn single_shot_clause(clause: Node) -> Option[list[Node]]:
    let count = clause.children.len() - 2
    if count < 1:
        return None
    if clause.children.get(count + 1).value == 'short':
        let action = clause.children.get(0)
        let tag = action.kind == 'ResumeExpression' ? '@handler.resume' : '@handler.abort'
        if not clause_prefix(action.children.get(0), allow_try=true):
            return None
        return [Node('ReturnStatement', tag, action.token, action.children)]
    let body: list[Node] = []
    for index in 0..count:
        body.append(clause.children.get(index))
    return single_shot_body(body)

fn single_shot_body(body: list[Node], allow_try: bool = false) -> Option[list[Node]]:
    let statements: list[Node] = []
    for node in body:
        let statement = single_shot_statement(node, allow_try)
        if statement is not Node:
            return None
        statements.append(statement)
    return statements

fn single_shot_statement(node: Node, allow_try: bool) -> Option[Node]:
    if node.kind == 'AbortExpression':
        return clause_prefix(node.children.get(0), allow_try) ? Node('ReturnStatement', '@handler.abort', node.token, node.children) : None
    if node.kind == 'ReturnStatement':
        if node.children.len() == 0:
            return Node(node.kind, '@handler.abort', node.token, [])
        let child = node.children.get(0)
        if child.kind in ['ResumeExpression', 'AbortExpression']:
            let tag = child.kind == 'ResumeExpression' ? '@handler.resume' : '@handler.abort'
            return clause_prefix(child.children.get(0), allow_try) ? Node(node.kind, tag, child.token, child.children) : None
        return clause_prefix(child, allow_try) ? Node(node.kind, '@handler.abort', node.token, node.children) : None
    if node.kind in ['LoopStatement', 'ForStatement']:
        return single_shot_loop(node, allow_try)
    if node.kind == 'TryStatement':
        return single_shot_try(node, allow_try)
    if node.kind != 'ConditionalStatement':
        return clause_prefix(node, allow_try) ? node : None
    let branches: list[Node] = []
    for branch in node.children:
        if branch.kind == 'ElseStatement':
            let statements = single_shot_body(branch.children, allow_try)
            if statements is not list[Node]:
                return None
            branches.append(Node(branch.kind, branch.value, branch.token, statements))
        else:
            let condition = branch.children.get(0)
            let body = branch.children.get(1)
            if not clause_prefix(condition, allow_try):
                return None
            let statements = single_shot_body(body.children, allow_try)
            if statements is not list[Node]:
                return None
            branches.append(Node(branch.kind, branch.value, branch.token,
                [condition, Node(body.kind, body.value, body.token, statements)]))
    return Node(node.kind, node.value, node.token, branches)

fn single_shot_loop(node: Node, allow_try: bool) -> Option[Node]:
    let limit = node.children.len() - 1
    let children: list[Node] = []
    for index in 0..limit:
        let child = node.children.get(index)
        if not clause_prefix(child, allow_try):
            return None
        children.append(child)
    let body = node.children.get(limit)
    let statements = single_shot_body(body.children, allow_try)
    if statements is not list[Node]:
        return None
    children.append(Node(body.kind, body.value, body.token, statements))
    return Node(node.kind, node.value, node.token, children)

fn single_shot_try(node: Node, allow_try: bool) -> Option[Node]:
    let protected = node.children.get(0)
    let catches = false
    let children: list[Node] = []
    for index in 1..node.children.len():
        let branch = node.children.get(index)
        if branch.kind == 'FinallyClause':
            if not clause_prefix(branch):
                return None
            children.append(branch)
        else:
            if catches or branch.children.len() > 2:
                return None
            let prefix: list[Node] = []
            if branch.children.len() == 2:
                let pattern = branch.children.get(0)
                if pattern.kind not in ['IdentifierPattern', 'Identifier', 'WildcardPattern']:
                    return None
                prefix.append(pattern)
            let body = branch.children.get(branch.children.len() - 1)
            let statements = single_shot_body(body.children, allow_try)
            if statements is not list[Node]:
                return None
            prefix.append(Node(body.kind, body.value, body.token, statements))
            children.append(Node(branch.kind, branch.value, branch.token, prefix))
            catches := true
    let statements = single_shot_body(protected.children, catches or allow_try)
    if statements is not list[Node]:
        return None
    let body = Node(protected.kind, protected.value, protected.token, statements)
    return Node(node.kind, node.value, node.token, [body, ...children])

fn clause_prefix(node: Node, allow_try: bool = false) -> bool:
    if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
        return true
    if node.kind == 'HandleExpression':
        # The nested handler owns its clauses. Its subject still belongs to this one.
        return clause_prefix(node.children.get(0), allow_try)
    if node.kind in ['ResumeExpression', 'AbortExpression', 'ReturnStatement', 'AwaitExpression', 'YieldStatement', 'YieldFromStatement']:
        return false
    if node.kind == 'TryExpression' and not allow_try:
        return false
    for child in node.children:
        if not clause_prefix(child, allow_try):
            return false
    return true
