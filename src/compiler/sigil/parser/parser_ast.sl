from lexer_core import Token

export const MAX_TREE_DEPTH: int64 = 2000

export record ParseIssue:
    message: string
    token: Token
    code: string = ''
    help: string = ''

export fn absent_location(token: Token) -> Token:
    return Token { kind: token.kind, value: token.value, line: 0, column: 0, end_column: 0 }

export class Node:
    pub kind: string
    pub value: string
    pub token: Token
    pub children: list[Node]

    pub fn new(kind: string, value: string, token: Token, children: list[Node]):
        self.kind = kind
        self.value = value
        self.token = token
        self.children = children

export class ParseReport:
    pub nodes: list[Node]
    pub errors: list[ParseIssue]

    fn new(nodes: list[Node], errors: list[ParseIssue]):
        self.nodes = nodes
        self.errors = errors


export fn depth_issue(nodes: list[Node]) -> Option[ParseIssue]:
    let pending: list[Node] = []
    let depths: list[int64] = []
    let index = nodes.len()
    loop index != 0:
        index -= 1
        pending.append(nodes.get(index))
        depths.append(1)
    loop pending.len() != 0:
        let node = pending.get(pending.len() - 1)
        let depth = depths.get(depths.len() - 1)
        let _ = pending.pop()
        let _ = depths.pop()
        # Blocks and length wrappers disappear in the semantic tree.
        # An effect list becomes metadata, not another nested type.
        if node.kind == 'EffectList':
            continue
        let transparent = node.kind == 'Block' or node.kind == 'ArrayLength'
        if not transparent and depth > MAX_TREE_DEPTH:
            return ParseIssue { message: 'Source nests too deeply', token: node.token, code: 'E0415',
                help: 'Give a part of the expression a name, or move a part of the code to a function' }
        let child_depth = transparent ? depth : depth + 1
        for child in node.children:
            pending.append(child)
            # The wire stores a type as a child. In the semantic shape it
            # is a field of a declaration or parameter descriptor.
            let in_descriptor = child.kind == 'TypeAnnotation' and (node.kind == 'Parameter' or node.kind == 'VariableDeclaration' or node.kind == 'ConstantDeclaration')
            depths.append(child_depth + int64(in_descriptor ? 1 : 0))
    return None

# `A | B` gives the node of `Union[A, B]`, at the position of its first member.
export fn union_token(first: Token) -> Token:
    return Token { kind: 'UNION', value: 'Union', line: first.line, column: first.column, end_column: first.end_column }
