from parser_ast import Node

export class DefaultExpression:
    pub label: string
    pub scope: string
    pub expression: Node
    pub kind: string
    pub names: list[string] = []
    pub types: list[string] = []
    pub error_kind: string = ''
    pub effectful: bool = false
    pub bindings: map[string, string] = {}

    fn new(label: string, scope: string, expression: Node, kind: string):
        self.label = label
        self.scope = scope
        self.expression = expression
        self.kind = kind

    pub fn add_parameter(self, name: string, kind: string) -> None:
        self.names.append(name)
        self.types.append(kind)

    pub fn result(self) -> string:
        return self.error_kind == '' ? self.kind : `Result[{self.kind}, {self.error_kind}]`

export fn default_uses_try(node: Node) -> bool:
    if node.kind == 'TryExpression':
        return true
    for child in node.children:
        if default_uses_try(child):
            return true
    return false
