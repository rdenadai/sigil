from parser_ast import Node

export const PIPELINE_ERROR_KIND = 'sigil_module_3_std_8_language_4_core___PipelineError'

export fn first_yield(body: list[Node]) -> Option[Node]:
    for node in body:
        if node.kind in ['YieldStatement', 'YieldFromStatement']:
            return node
        if node.kind not in ['FunctionDeclaration', 'LambdaExpression', 'ClassDeclaration', 'Decorator']:
            let found = first_yield(node.children)
            if found is Node:
                return found
    return None
