"""Generic type grammar for the parser."""

from src.lexer import TokenAnnotationTypes, TokenDelimiter, TokenIdentifier, TokenKeyword, TokenOperator
from src.parser.constants import TYPE_ANNOTATIONS
from src.parser.schema import ASTNode, ASTType


class GenericParserMixin:
    """Generic type annotation grammar."""

    def _parse_type_arguments(self) -> tuple[ASTNode, ...]:
        """Parse explicit type arguments such as ``[int32, string]``."""
        self._match({TokenDelimiter.LBRACKET})
        arguments = [self._parse_type_argument()]
        while self._accept({TokenDelimiter.COMMA}):
            arguments.append(self._parse_type_argument())
        self._match({TokenDelimiter.RBRACKET})
        return tuple(arguments)

    def _parse_type_argument(self) -> ASTNode:
        """Parse positional or named type arguments."""
        token = self._current_token()
        if (
            token is not None
            and token.type == TokenIdentifier.IDENTIFIER
            and self._next_token() is not None
            and self._next_token().type == TokenOperator.EQUAL
        ):
            self._advance()
            self._match({TokenOperator.EQUAL})
            return ASTNode(type=ASTType.NAMED_ARGUMENT, value=token.value, children=[self._parse_type()], token=token)
        return self._parse_type()

    def _parse_type_parameters(self) -> tuple[tuple[str, ...], tuple[str | ASTNode | None, ...]]:
        """Parse declaration type parameters such as ``[T, E: Sized]``."""
        self._match({TokenDelimiter.LBRACKET})
        parameters = []
        bounds: list[str | ASTNode | None] = []
        while True:
            parameters.append(self._match({TokenIdentifier.IDENTIFIER}).value)
            if self._accept({TokenDelimiter.COLON}):
                bound = self._parse_type()
                if bound.type == ASTType.IDENTIFIER:
                    bounds.append(bound.value)
                else:
                    bounds.append(bound)
            else:
                bounds.append(None)
            if not self._accept({TokenDelimiter.COMMA}):
                break
        self._match({TokenDelimiter.RBRACKET})
        return tuple(parameters), tuple(bounds)

    def _looks_like_explicit_application(self) -> bool:
        """Return whether ``name[...]`` is followed by a call parenthesis."""
        if self._next_token() is None or self._next_token().type != TokenDelimiter.LBRACKET:
            return False
        depth = 1
        for offset, token in enumerate(self.tokens[self.pos + 2 :], start=self.pos + 2):
            if token.type == TokenDelimiter.LBRACKET:
                depth += 1
            elif token.type == TokenDelimiter.RBRACKET:
                depth -= 1
                if depth == 0:
                    return offset + 1 < len(self.tokens) and self.tokens[offset + 1].type == TokenDelimiter.LPAREN
        return False

    def _looks_like_type_arguments(self) -> bool:
        """Return whether current tokens begin a non-empty type argument list."""
        token = self._next_token()
        return token is not None and token.type in TYPE_ANNOTATIONS | {
            TokenIdentifier.IDENTIFIER,
            TokenKeyword.UNION,
            TokenKeyword.SELF_TYPE,
        }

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

        if type_name == TokenAnnotationTypes.ARRAY:
            element = self._parse_type()
            self._match({TokenDelimiter.COMMA})
            length = self._expression()
            self._match({TokenDelimiter.RBRACKET})
            return ASTNode(type=ASTType.GENERIC_TYPE, value=type_name, children=[element, length], token=token)

        args = [self._parse_type_argument()]
        while self._accept({TokenDelimiter.COMMA}):
            args.append(self._parse_type_argument())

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
