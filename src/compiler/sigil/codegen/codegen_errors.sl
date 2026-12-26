from parser_ast import Node

export record CodegenError:
    message: string

export fn unsupported(node: Node) -> CodegenError:
    return CodegenError { message: `Native codegen has no lowering for {node.kind} at {node.token.line}:{node.token.column}` }
