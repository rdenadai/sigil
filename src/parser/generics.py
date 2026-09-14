"""Generic type grammar for the parser."""

from src.lexer import TokenDelimiter, TokenIdentifier, TokenKeyword
from src.parser.constants import TYPE_ANNOTATIONS
from src.parser.schema import ASTNode, ASTType


class GenericParserMixin:
    """Generic type annotation grammar."""

    def _parse_type(self) -> ASTNode:
        """Parse a type annotation, including generic form ``list[int32]``.

        Returns:
            ``IDENTIFIER`` node when the annotation is a bare type (scalar,
            custom, or collection without parameters). ``GENERIC_TYPE`` node
            when the annotation is parameterized (e.g. ``list[int32]``,
            ``map[int32, string]``). ``GENERIC_TYPE.children`` carries the
            element (or key, value) type AST.
        """
        token = self._match(TYPE_ANNOTATIONS | {TokenIdentifier.IDENTIFIER, TokenKeyword.UNION, TokenKeyword.SELF_TYPE})

        type_name = (
            token.type
            if token.type in TYPE_ANNOTATIONS
            else ("Self" if token.type == TokenKeyword.SELF_TYPE else token.value)
        )
        if not self._accept({TokenDelimiter.LBRACKET}):
            return ASTNode(type=ASTType.IDENTIFIER, value=type_name, token=token)

        args = [self._parse_type()]
        while self._accept({TokenDelimiter.COMMA}):
            args.append(self._parse_type())

        self._match({TokenDelimiter.RBRACKET})
        return ASTNode(type=ASTType.GENERIC_TYPE, value=type_name, children=args, token=token)

    def _looks_like_generic_type(self) -> bool:
        """Return whether current tokens begin a generic type annotation."""
        token = self._current_token()
        next_token = self._next_token()
        return (
            token is not None
            and token.type
            in TYPE_ANNOTATIONS | {TokenIdentifier.IDENTIFIER, TokenKeyword.UNION, TokenKeyword.SELF_TYPE}
            and next_token is not None
            and next_token.type == TokenDelimiter.LBRACKET
        )


__all__ = ["GenericParserMixin"]
