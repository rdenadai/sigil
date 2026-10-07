from src.codegen import CodeGenerator
from src.parser import ASTNode, ASTType


def test_codegen_walks_custom_literal_expansion_once() -> None:
    payload = ASTNode(type=ASTType.INTEGER_LITERAL, value="1")
    expansion = ASTNode(type=ASTType.BINARY_EXPRESSION, children=[payload, payload])
    custom = ASTNode(
        type=ASTType.CUSTOM_NUMERIC_LITERAL,
        value="m",
        children=[payload],
        metadata={"expanded_expression": expansion},
    )
    generator = object.__new__(CodeGenerator)

    nodes = list(generator._nodes(custom))

    assert sum(node is expansion for node in nodes) == 1
