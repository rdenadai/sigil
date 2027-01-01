from parser_ast import Node

export fn leading_contracts(body: list[Node]) -> list[Node]:
    let clauses: list[Node] = []
    for statement in body:
        if statement.kind != 'ContractClause':
            break
        clauses.append(statement)
    return clauses

export fn after_contracts(body: list[Node], count: int64) -> list[Node]:
    if count == 0:
        return body
    let commands: list[Node] = []
    for index in count..body.len():
        commands.append(body.get(index))
    return commands

record LoopExits:
    break_reachable: bool = false
    next_reachable: bool = true

fn constant_condition(condition: Node, value: string) -> bool:
    return condition.kind == 'BooleanLiteral' and condition.value == value

fn block_exits(body: list[Node]) -> LoopExits:
    let break_reachable = false
    let next_reachable = true
    for statement in body:
        if not next_reachable:
            break
        let exits = statement_exits(statement)
        break_reachable := break_reachable or exits.break_reachable
        next_reachable := exits.next_reachable
    return LoopExits { break_reachable: break_reachable, next_reachable: next_reachable }

fn statement_exits(node: Node) -> LoopExits:
    if node.kind == 'BreakStatement':
        return LoopExits { break_reachable: true, next_reachable: false }
    if node.kind in ['ContinueStatement', 'ReturnStatement', 'AbortExpression', 'HandlerTailMatch']:
        return LoopExits { next_reachable: false }
    if node.kind == 'LoopStatement' and loop_never_exits(node):
        return LoopExits { next_reachable: false }
    if node.kind == 'TryStatement':
        let protected = block_exits(node.children.get(0).children)
        let breaks = protected.break_reachable
        let falls = protected.next_reachable
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind == 'FinallyClause':
                let cleanup = block_exits(clause.children)
                if not cleanup.next_reachable:
                    return cleanup
                breaks := breaks or cleanup.break_reachable
            else:
                let recovery = block_exits(clause.children.get(clause.children.len() - 1).children)
                breaks := breaks or recovery.break_reachable
                falls := falls or recovery.next_reachable
        return LoopExits { break_reachable: breaks, next_reachable: falls }
    if node.kind != 'ConditionalStatement':
        return LoopExits {}
    let break_reachable = false
    let next_reachable = false
    for branch in node.children:
        let body = branch.children
        let final_branch = branch.kind == 'ElseStatement'
        if not final_branch:
            let condition = branch.children.get(0)
            if constant_condition(condition, 'false'):
                continue
            final_branch := constant_condition(condition, 'true')
            body := branch.children.get(1).children
        let exits = block_exits(body)
        break_reachable := break_reachable or exits.break_reachable
        next_reachable := next_reachable or exits.next_reachable
        if final_branch:
            return LoopExits { break_reachable: break_reachable, next_reachable: next_reachable }
    return LoopExits { break_reachable: break_reachable }

export fn loop_never_exits(node: Node) -> bool:
    let condition = node.children.get(0).children
    let infinite = condition.len() == 0 or constant_condition(condition.get(0), 'true')
    return infinite and not block_exits(node.children.get(1).children).break_reachable


export fn block_falls_through(body: list[Node]) -> bool:
    return block_exits(body).next_reachable

export fn loop_has_break(body: list[Node]) -> bool:
    return block_exits(body).break_reachable

export fn assignment_names(node: Node, names: set[string]) -> None:
    if ((node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']) and
        node.children.get(0).kind == 'Identifier'):
        names.add(node.children.get(0).value)
    if node.kind == 'DestructuringAssignment':
        let targets = [node.children.get(1)]
        loop targets.len() > 0:
            let target = targets.pop()
            if target is Node:
                if target.kind in ['Identifier', 'IdentifierPattern', 'RestPattern']:
                    names.add(target.value)
                for part in target.children:
                    targets.append(part)
    for child in node.children:
        assignment_names(child, names)

fn add_names(target: set[string], source: set[string]) -> None:
    for name in source:
        target.add(name)

record LoopWrites:
    next_names: set[string]
    continue_names: set[string]
    break_names: set[string] = {}
    falls_through: bool = true
    continues: bool = false
    breaks: bool = false

fn block_writes(body: list[Node]) -> LoopWrites:
    let next_names: set[string] = {}
    let continue_names: set[string] = {}
    let break_names: set[string] = {}
    let continues = false
    let breaks = false
    for node in body:
        let writes = statement_writes(node)
        if writes.continues:
            continues := true
            add_names(continue_names, next_names)
            add_names(continue_names, writes.continue_names)
        if writes.breaks:
            breaks := true
            add_names(break_names, next_names)
            add_names(break_names, writes.break_names)
        if not writes.falls_through:
            return LoopWrites { next_names: {}, continue_names: continue_names, break_names: break_names,
                                falls_through: false, continues: continues, breaks: breaks }
        add_names(next_names, writes.next_names)
    return LoopWrites { next_names: next_names, continue_names: continue_names, break_names: break_names,
                        continues: continues, breaks: breaks }

fn statement_writes(node: Node) -> LoopWrites:
    let next_names: set[string] = {}
    let continue_names: set[string] = {}
    if node.kind == 'ContinueStatement':
        return LoopWrites { next_names: next_names, continue_names: continue_names, falls_through: false, continues: true }
    if node.kind == 'BreakStatement':
        return LoopWrites { next_names: next_names, continue_names: continue_names, falls_through: false, breaks: true }
    if node.kind in ['ReturnStatement', 'AbortExpression']:
        return LoopWrites { next_names: next_names, continue_names: continue_names, falls_through: false }
    if node.kind in ['LoopStatement', 'ForStatement']:
        let conditional = node.kind == 'LoopStatement'
        let body = node.children.get(conditional ? 1 : 2).children
        let inner = block_writes(body)
        add_names(next_names, inner.next_names)
        add_names(next_names, inner.continue_names)
        add_names(next_names, inner.break_names)
        if conditional:
            for expression in node.children.get(0).children:
                assignment_names(expression, next_names)
        else:
            assignment_names(node.children.get(1), next_names)
        return LoopWrites { next_names: next_names, continue_names: continue_names,
                            falls_through: not conditional or not loop_never_exits(node) }
    if node.kind != 'ConditionalStatement':
        assignment_names(node, next_names)
        return LoopWrites { next_names: next_names, continue_names: continue_names }
    let tested: set[string] = {}
    let break_names: set[string] = {}
    let falls_through = false
    let continues = false
    let breaks = false
    let has_else = false
    for branch in node.children:
        let body = branch.children
        if branch.kind == 'ElseStatement':
            has_else := true
        else:
            assignment_names(branch.children.get(0), tested)
            body := branch.children.get(1).children
        let branch_writes = block_writes(body)
        if branch_writes.falls_through:
            add_names(next_names, tested)
            add_names(next_names, branch_writes.next_names)
            falls_through := true
        if branch_writes.continues:
            add_names(continue_names, tested)
            add_names(continue_names, branch_writes.continue_names)
            continues := true
        if branch_writes.breaks:
            add_names(break_names, tested)
            add_names(break_names, branch_writes.break_names)
            breaks := true
    if not has_else:
        add_names(next_names, tested)
    return LoopWrites { next_names: next_names, continue_names: continue_names, break_names: break_names,
                        falls_through: falls_through or not has_else, continues: continues, breaks: breaks }

export fn loop_repeated_names(body: list[Node], condition: list[Node]) -> set[string]:
    let writes = block_writes(body)
    let repeated: set[string] = {}
    add_names(repeated, writes.next_names)
    add_names(repeated, writes.continue_names)
    for expression in condition:
        assignment_names(expression, repeated)
    return repeated

export fn loop_break_names(body: list[Node]) -> set[string]:
    return block_writes(body).break_names

# Expression statements evaluate their source even when no value survives.
# Keep this list shared so every accepted managed temporary is released by
# code generation. Handler control transfers have separate statement rules.
export fn discarded_expression(kind: string) -> bool:
    return kind in ['ArrayLiteral', 'AssertMatchesCall', 'AwaitExpression', 'BinaryExpression', 'BooleanLiteral',
                    'ByteLiteral', 'CallExpression', 'CastExpression', 'ChainedComparisonExpression', 'CharLiteral',
                    'ClassMemberAccess', 'CoalesceExpression', 'ComplexLiteral', 'ComptimeExpression', 'CustomNumericLiteral', 'FloatLiteral',
                    'Identifier', 'IndexedCall', 'IndexExpression', 'IntegerLiteral', 'JunctionLiteral', 'LambdaExpression',
                    'ListLiteral', 'LogicalExpression', 'MapLiteral', 'MatrixLiteral', 'NoneLiteral', 'PerformExpression',
                    'PipeExpression', 'RangeExpression', 'ReceiverMember', 'RecordLiteral', 'SafeMemberExpression',
                    'SetLiteral', 'StringLiteral', 'StringTemplate', 'TernaryExpression', 'TryExpression', 'TupleLiteral',
                    'TypeTest', 'UnaryExpression']

# A tuple consumed by patterns need only freeze the suffix that some arm
# can keep as a tuple. The plan contains one child per direct element.
export fn direct_tuple_plan(value: Node, patterns: list[Node]) -> Option[Node]:
    let source = value
    loop source.kind == 'Parenthesized':
        source := source.children.get(0)
    if source.kind != 'TupleLiteral':
        return None
    let pending: list[Node] = []
    for entry in patterns:
        pending.append(entry)
    let tuples: list[Node] = []
    let count = source.children.len()
    loop pending.len() > 0:
        let pattern = pending.pop()
        if pattern is not Node:
            break
        if pattern.kind in ['OrPattern', 'TypePattern']:
            for child in pattern.children:
                pending.append(child)
        else if pattern.kind == 'TuplePattern':
            tuples.append(pattern)
            let length = pattern.children.len()
            if length > 0:
                let last = pattern.children.get(length - 1)
                if last.kind == 'RestPattern' and last.value != '_' and length - 1 < count:
                    count := length - 1
        else if pattern.kind != 'WildcardPattern':
            return None
    let children: list[Node] = []
    for index in 0..count:
        let child = source.children.get(index)
        let nested: list[Node] = []
        for pattern in tuples:
            if index < pattern.children.len() and pattern.children.get(index).kind != 'RestPattern':
                nested.append(pattern.children.get(index))
        children.append(direct_tuple_plan(child, nested) ?? Node('WildcardPattern', '_', child.token, []))
    return Node('TuplePattern', '', source.token, children)

export fn match_tuple_plan(node: Node) -> Option[Node]:
    let patterns: list[Node] = []
    for index in 1..node.children.len():
        patterns.append(node.children.get(index).children.get(0))
    return direct_tuple_plan(node.children.get(0), patterns)

# A selector is a member, not a reference to the surrounding variable.
# Match arms, callback parameters and handler bindings can shadow it.
fn loop_pattern_declares(node: Node, name: string) -> bool:
    if node.kind in ['BindingPattern', 'IdentifierPattern', 'RestPattern', 'ShorthandPattern'] and node.value == name:
        return true
    for part in node.children:
        if loop_pattern_declares(part, name):
            return true
    return false

export fn loop_contract_names(node: Node, name: string, member: bool = false) -> bool:
    if not member and node.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression'] and node.value == name:
        return true
    if node.kind == 'MatchArm' and loop_pattern_declares(node.children.get(0), name):
        return false
    if node.kind == 'LambdaExpression':
        for parameter in node.children.get(0).children:
            if parameter.value == name:
                return false
    if node.kind == 'HandlerClause':
        for binding in node.children:
            if binding.kind == 'HandlerBinding' and binding.value == name:
                return false
    for index in 0..node.children.len():
        let child = node.children.get(index)
        let selector = node.kind == 'ClassMemberAccess' or node.kind == 'SafeMemberExpression' and index != 0
        if loop_contract_names(child, name, member=selector):
            return true
    return false
