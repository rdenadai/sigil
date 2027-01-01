from parser_ast import Node

export record CodegenError:
    message: string

# A handler that needs resumable frames cannot follow a function value that the compiler cannot name (#812).
export const UNNAMED_FUNCTION_HINT = 'A function value of this type may be one that the native compiler cannot resume through yet (issue #812), such as one of another module, a generic or asynchronous function, a lambda of a generic function, an overridden method or a function with a precondition'

export fn unsupported(node: Node) -> CodegenError:
    if node.kind == 'HandlerClause':
        return CodegenError { message: `Native codegen cannot compile the handler at {node.token.line}:{node.token.column}. {UNNAMED_FUNCTION_HINT}` }
    return CodegenError { message: `Native codegen has no lowering for {node.kind} at {node.token.line}:{node.token.column}` }
