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
