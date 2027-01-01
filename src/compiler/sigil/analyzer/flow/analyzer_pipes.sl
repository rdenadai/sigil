from lexer_core import Token
from parser_ast import Node

export fn replace_pipe_placeholder(node: Node, input: Node) -> Node:
    if node.kind == 'Identifier' and node.value == '_':
        return input
    if node.children.len() == 0:
        return node
    let children: list[Node] = []
    for child in node.children:
        children.append(replace_pipe_placeholder(child, input))
    return Node(node.kind, node.value, node.token, children)

export fn lower_pipe_stage(stage: Node, left: Node, token: Token) -> Node:
    if stage.kind == 'ReceiverMember' and stage.children.len() == 2:
        let selector = stage.children.get(1)
        let call = lower_pipe_stage(selector, left, selector.token)
        return Node(stage.kind, stage.value, stage.token, [stage.children.get(0), call])
    if stage.kind == 'ClassMemberAccess' and stage.children.len() > 0:
        let next = stage.children.get(0)
        let children = [lower_pipe_stage(next, left, next.token)]
        for index in 1..stage.children.len():
            children.append(stage.children.get(index))
        return Node(stage.kind, stage.value, stage.token, children)
    let arguments: list[Node] = [left]
    for part in stage.children:
        arguments.append(part)
    return Node(stage.kind == 'IndexedCall' ? stage.kind : 'CallExpression', stage.value, token, arguments)
