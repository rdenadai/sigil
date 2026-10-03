"""Decorator declaration parsing."""

from src.lexer import TokenIndentation, TokenOperator
from src.parser.schema import ASTNode, ASTType, ParserError


class DecoratorParserMixin:
    def _decorated_statement(self) -> ASTNode:
        token = self._match({TokenOperator.AT})
        decorator = self._expression()
        self._match({TokenIndentation.NEWLINE})
        declaration = self._statement()
        if declaration is None:
            raise ParserError("Decorator must precede a declaration", token.type, token.value, token.line, token.column)
        if declaration.type == ASTType.MAIN_DECLARATION:
            raise ParserError("Decorators cannot be applied to main", token.type, token.value, token.line, token.column)
        if declaration.type not in {ASTType.CLASS_DECLARATION, ASTType.FUNCTION_DECLARATION, ASTType.DECORATOR}:
            raise ParserError(
                "Decorators may only precede function or class declarations",
                token.type,
                token.value,
                token.line,
                token.column,
            )
        return ASTNode(
            type=ASTType.DECORATOR,
            value=decorator,
            children=[declaration],
            token=token,
        )
