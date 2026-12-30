import std.files.fs as fs
from compiler_diagnostics import json_string
from lexer_core import Token, scan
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

fn token_text(token: Token) -> string:
    return `Token(type={token.kind}, value={json_string(token.value)}, line={token.line}, column={token.column}, end_column={token.end_column})`

export fn write_frontend(unit: CompileUnit, tokens_file: string, ast_file: string) -> Result[None, Error]:
    let tokens: list[string] = []
    for token in scan(unit.source).tokens:
        tokens.append(token_text(token))
    try fs.write_text(tokens_file, '\n'.join(tokens))

    # Emit children in source order without recursing or copying a growing indentation prefix.
    let parts: list[string] = ['[']
    let pending: list[list[Node]] = [unit.nodes]
    let indices: list[int64] = [0]
    loop pending.len() > 0:
        let depth = pending.len() - 1
        let nodes = pending.get(depth)
        let index = indices.get(depth)
        if index == nodes.len():
            let _ = pending.remove(depth)
            let _ = indices.remove(depth)
            parts.append(depth == 0 ? ']' : '])')
            continue
        if index > 0:
            parts.append(', ')
        let node = nodes.get(index)
        indices.set(depth, index + 1)
        parts.append(`ASTNode(type={node.kind}, value={json_string(node.value)}, token={token_text(node.token)}, children=[`)
        pending.append(node.children)
        indices.append(0)
    try fs.write_text(ast_file, ''.join(parts))
    return Ok(None)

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
