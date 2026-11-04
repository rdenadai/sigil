"""Junction constructor expression parsing."""

from src.lexer import TokenDelimiter, TokenKeyword
from src.parser.schema import ASTNode, ASTType


class JunctionParserMixin:
    def _factor(self) -> ASTNode:
        token = self._current_token()
        if (
            token is None
            or type(token.type) is not TokenKeyword
            or token.type not in {TokenKeyword.ANY, TokenKeyword.ALL}
        ):
            return super()._factor()

        self._advance()
        self._match({TokenDelimiter.LPAREN})
        values: list[ASTNode] = []
        if self._current_token() and self._current_token().type != TokenDelimiter.RPAREN:
            values.append(self._expression())
            while self._accept({TokenDelimiter.COMMA}):
                values.append(self._expression())
        self._match({TokenDelimiter.RPAREN})
        return ASTNode(type=ASTType.JUNCTION_LITERAL, value=token.type, children=values, token=token)
