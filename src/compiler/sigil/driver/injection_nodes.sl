from lexer_core import Token
from parser_ast import Node

# Builders of the syntax nodes that the injection pass writes.

export fn name_node(name: string, at: Token) -> Node:
    return Node('Identifier', name, at, [])

export fn type_node(name: string, at: Token, arguments: list[Node] = []) -> Node:
    return Node('TypeAnnotation', name, at, arguments)

export fn call_node(name: string, at: Token, arguments: list[Node]) -> Node:
    return Node('CallExpression', name, at, arguments)

export fn return_node(value: Node) -> Node:
    return Node('ReturnStatement', 'RETURN', value.token, [value])

export fn let_node(name: string, at: Token, parts: list[Node]) -> Node:
    return Node('VariableDeclaration', name, at, parts)

export fn discard_none(at: Token) -> Node:
    return Node('NoneLiteral', 'None', at, [])

export fn routine_node(name: string, at: Token, parameters: list[Node], returned: Option[Node],
                       body: list[Node], generics: list[Node] = [], mode: string = '++') -> Node:
    let result: list[Node] = []
    if returned is Node:
        result.append(returned)
    return Node('FunctionDeclaration', name, at, [
        Node('Parameters', mode, at, parameters),
        Node('ReturnType', '', at, result),
        Node('Block', '', at, body),
        Node('TypeParameters', '', at, generics),
        Node('EffectList', '', at, []),
    ])

export fn parameter_node(name: string, at: Token, annotation: Node) -> Node:
    return Node('Parameter', name, at, [annotation])

fn arm(kind: string, at: Token, value: Node) -> Node:
    let payload = Node('WildcardPattern', '', at, [])
    return Node('MatchArm', '', at, [Node('ResultPattern', kind, at, [payload]), value])

export fn result_match(subject: Node, ok: Node, failed: Node) -> Node:
    let at = subject.token
    return Node('MatchStatement', '', at, [subject, arm('Ok', at, ok), arm('Err', at, failed)])

export const COPY_COLUMNS: int64 = 100000

# Annotations are keyed by source position. A generated function takes a
# column of its own, which the diagnostics map back.
export fn fresh_token(at: Token, serial: int64) -> Token:
    let column = at.column + serial * COPY_COLUMNS
    return Token { kind: at.kind, value: at.value, line: at.line, column: column, end_column: column + 1 }

export fn success_test(name: string, at: Token, outcome: Node) -> Node:
    let yes = Node('BooleanLiteral', 'true', at, [])
    let no = Node('BooleanLiteral', 'false', at, [])
    let answered = result_match(name_node('.outcome', at), yes, no)
    answered.kind := 'MatchExpression'
    return routine_node(name, at, [parameter_node('.outcome', at, outcome)], type_node('BOOL', at), [return_node(answered)])

export const WAITING = 'async++'

export fn await_node(value: Node) -> Node:
    return Node('AwaitExpression', '', value.token, [value])

export fn when_node(condition: Node, then: list[Node], otherwise: list[Node] = []) -> Node:
    let at = condition.token
    let branches = [Node('IfStatement', '', at, [condition, Node('Block', '', at, then)])]
    if otherwise.len() != 0:
        branches.append(Node('ElseStatement', '', at, otherwise))
    return Node('ConditionalStatement', '', at, branches)

# The statements that start a Task of an asynchronous scope and hold this one
# until it has ended, also when this one is cancelled. `name` then awaits it.
export fn drained(name: string, started: Node) -> list[Node]:
    let at = started.token
    return [let_node(name, at, [started]), call_node('.drain', at, [name_node(name, at)])]

export fn unexported(node: Node) -> Node:
    if node.kind == 'ExportDeclaration' and node.value == 'declaration':
        return node.children.get(0)
    return node

# `@inject` of the compiler, unless the module binds the name itself.
export fn inject_attribute(node: Node) -> bool:
    if node.kind != 'Decorator':
        return false
    let attribute = node.children.get(0)
    return (attribute.kind == 'Identifier' or attribute.kind == 'CallExpression') and attribute.value == 'inject'

export fn local_names(node: Node, names: set[string], nested: bool):
    if nested and node.kind in ['Parameter', 'VariableDeclaration', 'ConstantDeclaration', 'FunctionDeclaration',
                                'IdentifierPattern', 'BindingPattern', 'HandlerBinding']:
        names.add(node.value)
    for child in node.children:
        local_names(child, names, nested or node.kind == 'FunctionDeclaration' or node.kind == 'MainDeclaration')

# `value.member`, `call().member` and `value?.member`: a CallExpression under
# one of these calls a method or a qualified function, never the function of
# this module that has its name.
export const MEMBERS = ['ClassMemberAccess', 'ReceiverMember', 'SafeMemberExpression']

export fn selector_index(node: Node) -> int64:
    return node.kind == 'ClassMemberAccess' ? 0 : 1
