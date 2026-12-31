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
                       body: list[Node], generics: list[Node] = []) -> Node:
    let result: list[Node] = []
    if returned is Node:
        result.append(returned)
    return Node('FunctionDeclaration', name, at, [
        Node('Parameters', '++', at, parameters),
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
