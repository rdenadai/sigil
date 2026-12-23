"""The program that an entry file without `main` stands for: its top-level statements."""

from __future__ import annotations

from src.lexer.token import TokenAnnotationTypes
from src.module_graph import ModuleGraph
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType

# The top-level forms that do something. A file with only declarations is a library module or a test file, even
# when a binding calls a function for its value.
_RUNNABLE = {
    ASTType.ASSIGNMENT_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.CLASS_MEMBER_ACCESS,
    ASTType.COALESCE_EXPRESSION,
    ASTType.DESTRUCTURING_ASSIGNMENT,
    ASTType.SAFE_MEMBER_EXPRESSION,
    ASTType.TERNARY_EXPRESSION,
    ASTType.UNARY_EXPRESSION,
}


def has_c_exports(graph: ModuleGraph) -> bool:
    """Tell whether a module of the program has a function that C code can call."""
    return any(
        node.metadata.get("c_export")
        for module in graph.modules.values()
        for item in module.ast["body"]
        for node in (item.children if item.type == ASTType.EXPORT_DECLARATION else (item,))
    )


def complete_entry(body: list[ASTNode], name: str) -> str | None:
    """Give a file without `main` an empty one, or return why there is nothing to run.

    The module initializer already runs the top-level statements in order, before `main`.
    """
    if any(node.type == ASTType.MAIN_DECLARATION for node in body):
        return None
    if any(node.type in _RUNNABLE for node in body):
        declaration = ASTFunctionDeclaration("main", [], TokenAnnotationTypes.NONE)
        body.append(ASTNode(ASTType.MAIN_DECLARATION, declaration, [], body[-1].token))
        return None
    problem = f"'{name}' has nothing to run: it has no `fn main()` and no top-level statements"
    if any(node.type == ASTType.TEST_DECLARATION for node in body):
        problem += f"; run its tests with `sigil test {name}`"
    return problem
