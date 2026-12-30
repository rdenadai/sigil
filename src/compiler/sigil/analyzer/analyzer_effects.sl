from lexer_core import Token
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
    pub direct_call: Option[Token] = None
    pub propagation: Option[Token] = None
    pub separate_frame: bool = false

    pub fn suspension(self, token: Token) -> None:
        let direct = self.direct_call
        if direct is not Token or direct.line != token.line or direct.column != token.column:
            self.separate_frame := true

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
export fn single_shot_clause(clause: Node, direct_loops: bool = false, result_clause: bool = false) -> Option[list[Node]]:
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
    let consuming: set[string] = {}
    let _ = resumes_after_block(body, false, consuming, direct_loops)
    for statement in body:
        if has_resume(statement, consuming):
            return None
    return single_shot_body(body, result_clause)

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
        return single_shot_return(node, allow_try)
    if node.kind in ['LoopStatement', 'ForStatement']:
        return single_shot_loop(node, allow_try)
    if node.kind == 'TryStatement':
        return single_shot_try(node, allow_try)
    if node.kind == 'MatchStatement' and node.children.len() > 1:
        # Only an unconditional catch-all closes every path. A guarded
        # wildcard must leave the ordinary fall-through check in place.
        let last = node.children.get(node.children.len() - 1)
        if last.children.len() == 2 and last.children.get(0).kind == 'WildcardPattern':
            let terminal = true
            for index in 1..node.children.len():
                let arm = node.children.get(index)
                if arm.children.get(arm.children.len() - 1).kind != 'AbortExpression':
                    terminal := false
            if terminal:
                let expression = Node('MatchExpression', node.value, node.token, node.children)
                return single_shot_return(Node('ReturnStatement', '', node.token, [expression]), allow_try)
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

fn single_shot_return(node: Node, allow_try: bool) -> Option[Node]:
    if node.children.len() == 0:
        return Node(node.kind, '@handler.abort', node.token, [])
    let value = node.children.get(0)
    if value.kind in ['ResumeExpression', 'AbortExpression']:
        let tag = value.kind == 'ResumeExpression' ? '@handler.resume' : '@handler.abort'
        return clause_prefix(value.children.get(0), allow_try) ? Node(node.kind, tag, value.token, value.children) : None
    if clause_prefix(value, allow_try):
        return Node(node.kind, '@handler.abort', node.token, node.children)
    if value.kind == 'Parenthesized':
        return single_shot_return(Node(node.kind, '', node.token, value.children), allow_try)
    if value.kind == 'TernaryExpression' and clause_prefix(value.children.get(0), allow_try):
        let yes = single_shot_return(Node(node.kind, '', node.token, [value.children.get(1)]), allow_try)
        let no = single_shot_return(Node(node.kind, '', node.token, [value.children.get(2)]), allow_try)
        if yes is Node and no is Node:
            let branch = Node('IfStatement', '', value.token, [value.children.get(0), Node('Block', '', value.token, [yes])])
            return Node('ConditionalStatement', '', value.token, [branch, Node('ElseStatement', '', value.token, [no])])
    if value.kind == 'MatchExpression' and clause_prefix(value.children.get(0), allow_try):
        let parts = [value.children.get(0)]
        for index in 1..value.children.len():
            let arm = value.children.get(index)
            let last = arm.children.len() - 1
            let children: list[Node] = []
            for part in 0..last:
                let pattern = arm.children.get(part)
                if not clause_prefix(pattern, allow_try):
                    return None
                children.append(pattern)
            let result = single_shot_return(Node(node.kind, '', node.token, [arm.children.get(last)]), allow_try)
            if result is not Node:
                return None
            children.append(result)
            parts.append(Node('HandlerTailArm', '', arm.token, children))
        return Node('HandlerTailMatch', '', value.token, parts)
    return None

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

fn resume_site(node: Node) -> string:
    return `{node.token.line}:{node.token.column}`

fn has_resume(node: Node, consumed: set[string] = {}) -> bool:
    if node.kind == 'ResumeExpression' and not consumed.contains(resume_site(node)):
        return true
    if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
        return false
    if node.kind == 'HandleExpression':
        return has_resume(node.children.get(0), consumed)
    for child in node.children:
        if has_resume(child, consumed):
            return true
    return false

fn note_last_value(node: Node, resumed: bool, found: set[string]) -> None:
    if node.kind == 'ResumeExpression':
        if not resumed and not has_resume(node.children.get(0)):
            found.add(resume_site(node))
    else if node.kind == 'Parenthesized':
        note_last_value(node.children.get(0), resumed, found)
    else if node.kind == 'TernaryExpression':
        let earlier = resumed or has_resume(node.children.get(0))
        for index in 1..node.children.len():
            note_last_value(node.children.get(index), earlier, found)
    else if node.kind == 'MatchExpression':
        let earlier = resumed or has_resume(node.children.get(0))
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let value = arm.children.len() - 1
            for part in 0..value:
                earlier := earlier or has_resume(arm.children.get(part))
            note_last_value(arm.children.get(value), earlier, found)

fn resumes_after_branch(node: Node, resumed: bool, found: set[string]) -> bool:
    let earlier = resumed
    let branches_resume = false
    for branch in node.children:
        let body = branch.children
        if branch.kind != 'ElseStatement':
            earlier := earlier or has_resume(body.get(0))
            body := body.get(1).children
        let after = resumes_after_block(body, earlier, found)
        branches_resume := branches_resume or after
    return earlier or branches_resume

fn resumes_after_try(node: Node, resumed: bool, found: set[string]) -> bool:
    for clause in node.children:
        if clause.kind == 'FinallyClause':
            return resumed or has_resume(node)
    let body = node.children.get(0)
    let after = resumes_after_block(body.children, resumed, found)
    let can_fail = resumed or has_resume(body, found)
    for index in 1..node.children.len():
        let clause = node.children.get(index)
        let catch_body = clause.children.get(clause.children.len() - 1)
        let caught = resumes_after_block(catch_body.children, can_fail, found)
        after := after or caught
    return after

fn resumes_after_block(statements: list[Node], resumed: bool, found: set[string], direct_loops: bool = false) -> bool:
    let earlier = resumed
    for statement in statements:
        if statement.kind == 'ReturnStatement':
            if statement.children.len() != 0:
                note_last_value(statement.children.get(0), earlier, found)
            return false
        if statement.kind == 'AbortExpression':
            return false
        if statement.kind == 'ConditionalStatement':
            earlier := resumes_after_branch(statement, earlier, found)
        else if statement.kind == 'TryStatement':
            earlier := resumes_after_try(statement, earlier, found)
        else if direct_loops and statement.kind in ['LoopStatement', 'ForStatement']:
            # Only a tail return can consume a continuation in a loop.
            # A non-tail resume could have run in any previous iteration.
            let candidates: set[string] = {}
            let body = statement.children.get(statement.children.len() - 1)
            let _ = resumes_after_block(body.children, earlier, candidates)
            if has_resume(statement, candidates):
                earlier := true
            else:
                for site in candidates:
                    found.add(site)
        else:
            earlier := earlier or has_resume(statement)
    return earlier

export fn last_resumes(statements: list[Node]) -> set[string]:
    let found: set[string] = {}
    let _ = resumes_after_block(statements, false, found)
    return found
