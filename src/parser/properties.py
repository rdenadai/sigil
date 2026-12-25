"""The functions behind the `from` clauses of a test declaration (SEP-054)."""

from src.lexer import Token
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

# Names with a dot cannot be written in a program, so they never meet one of its names.
DRAW_EFFECT = ".Draw"
DRAWN_VALUE = ".drawn"
# The operations of std.language.testing.Draw with the names of their parameters. Each is answered by the native
# `sigil_draw_<operation>`, which reads the choice sequence of the case.
DRAW_OPERATIONS = {
    "int32": ("low", "high"),
    "int64": ("low", "high"),
    "float64": ("low", "high"),
    "bool": (),
    "size": (),
    "choice": ("count",),
}


def draw_native(operation: str) -> str:
    return f".draw_{operation}"


def generator_name(test: str, parameter: str) -> str:
    return f"{test} from '{parameter}'"


def generator_function(test: str, param: ASTTypeValue, source: ASTNode, token: Token) -> ASTNode:
    """Return a function that gives the value of `<source>`, under a handler that answers every draw.

    The value goes through a `let` of the parameter's type, so that a literal takes that type.
    """
    at = source.token or token
    clauses = [
        ASTNode(
            type=ASTType.HANDLER_CLAUSE,
            value=(DRAW_EFFECT, operation, names),
            children=[
                ASTNode(
                    type=ASTType.RESUME_EXPRESSION,
                    children=[
                        ASTNode(
                            type=ASTType.CALL_EXPRESSION,
                            value=draw_native(operation),
                            children=[ASTNode(type=ASTType.IDENTIFIER, value=name, token=at) for name in names],
                            token=at,
                        )
                    ],
                    token=at,
                )
            ],
            token=at,
            metadata={"short_form": True},
        )
        for operation, names in DRAW_OPERATIONS.items()
    ]
    handled = ASTNode(type=ASTType.HANDLE_EXPRESSION, children=[source, *clauses], token=at)
    return ASTNode(
        type=ASTType.FUNCTION_DECLARATION,
        value=ASTFunctionDeclaration(
            name=generator_name(test, param.name),
            params=[],
            return_type=param.value,
            return_type_name=param.type_name,
            return_type_node=param.declared_type,
        ),
        children=[
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(
                    name=DRAWN_VALUE, var_type=param.value, type_name=param.type_name, declared_type=param.declared_type
                ),
                children=[handled],
                token=at,
            ),
            ASTNode(
                type=ASTType.RETURN_STATEMENT,
                children=[ASTNode(type=ASTType.IDENTIFIER, value=DRAWN_VALUE, token=at)],
                token=at,
            ),
        ],
        token=at,
    )


__all__ = ["DRAW_EFFECT", "DRAW_OPERATIONS", "draw_native", "generator_function", "generator_name"]
