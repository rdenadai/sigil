"""Loops: `loop` and `for`."""

from src.lexer import TokenDelimiter, TokenIdentifier, TokenKeyword
from src.parser.base import ParserBase
from src.parser.schema import ASTNode, ASTType, ParserError


class LoopParserMixin(ParserBase):
    def _loop_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.LOOP})
        outer_depth = self._indentation_depth()
        try:
            current = self._current_token()
            condition = self._expression() if current and current.type != TokenDelimiter.COLON else None  # type: ignore[attr-defined]
            self._match({TokenDelimiter.COLON})
            body = self._get_wrapped_block()  # type: ignore[attr-defined]
        except ParserError:
            self._synchronize_nested_block(outer_depth)
            raise
        return ASTNode(type=ASTType.LOOP_STATEMENT, value=condition, children=body, token=token)

    def _for_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.FOR})
        outer_depth = self._indentation_depth()
        try:
            iterator = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
            iterators = [ASTNode(type=ASTType.IDENTIFIER, value=iterator.value, token=iterator)]
            if self._accept({TokenDelimiter.COMMA}):
                item = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                iterators.append(ASTNode(type=ASTType.IDENTIFIER, value=item.value, token=item))
            self._match({TokenKeyword.IN})
            iterable = self._expression()  # type: ignore[attr-defined]
            self._match({TokenDelimiter.COLON})
            body = self._get_wrapped_block()  # type: ignore[attr-defined]
        except ParserError:
            self._synchronize_nested_block(outer_depth)
            raise
        return ASTNode(type=ASTType.FOR_STATEMENT, value=iterators, children=iterators + [iterable] + body, token=token)
