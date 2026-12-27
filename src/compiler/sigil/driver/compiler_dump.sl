from lexer_core import scan
from parser_ast import Node
from source_unit import CompileUnit

class AstEntry:
    pub node: Node
    pub indent: string

    fn new(node: Node, indent: string):
        self.node = node
        self.indent = indent

fn push_entries(pending: list[AstEntry], nodes: list[Node], indent: string) -> None:
    let index = nodes.len()
    loop index > 0:
        index -= 1
        pending.append(AstEntry(nodes.get(index), indent))

export fn dump_frontend(unit: CompileUnit) -> None:
    print('Tokens:')
    print('--------------------')
    for token in scan(unit.source).tokens:
        print(token)

    print('\nAST:')
    print('--------------------')
    let pending: list[AstEntry] = []
    push_entries(pending, unit.nodes, '')
    loop pending.len() > 0:
        let entry = pending.remove(pending.len() - 1)
        let node = entry.node
        print(`{entry.indent}{node.kind} {node.value} ({node.token.line}:{node.token.column})`)
        push_entries(pending, node.children, `{entry.indent}  `)

    print('\nSemantic Analysis:')
    print('--------------------')
    for signature in unit.analysis.signatures:
        print(`{signature.name}({', '.join(signature.parameter_types)}) -> {signature.return_type}`)
    for binding in unit.analysis.bindings:
        print(`{binding.name}: {binding.type_name}`)
    for annotation in unit.analysis.annotations:
        print(`{annotation.token.line}:{annotation.token.column} {annotation.kind}: {annotation.inferred}`)

export fn dump_llvm(ir: string) -> None:
    print('\nLLVM IR:')
    print('--------------------')
    print(ir)
