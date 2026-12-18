"""Generic type grammar for the parser."""

from src.lexer import Token, TokenAnnotationTypes, TokenDelimiter, TokenIdentifier, TokenKeyword, TokenOperator
from src.parser.constants import TYPE_ANNOTATIONS
from src.parser.schema import ASTNode, ASTType, ParserError


class GenericParserMixin:
    """Generic type annotation grammar."""

    pos: int
    tokens: list[Token]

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
        current = self._current_token()
        if current is not None and current.type == TokenDelimiter.LBRACKET:
            start = self.pos + 1
        elif self._next_token() is not None and self._next_token().type == TokenDelimiter.LBRACKET:
            start = self.pos + 2
        else:
            return False
        if start >= len(self.tokens) or self.tokens[start].type not in TYPE_ANNOTATIONS | {
            TokenIdentifier.IDENTIFIER,
            TokenKeyword.UNION,
            TokenKeyword.ANY,
            TokenKeyword.ALL,
            TokenKeyword.SELF_TYPE,
        }:
            return False
        depth = 1
        for offset, token in enumerate(self.tokens[start:], start=start):
            if token.type == TokenDelimiter.LBRACKET:
                depth += 1
            elif token.type == TokenDelimiter.RBRACKET:
                depth -= 1
                if depth == 0:
                    return offset + 1 < len(self.tokens) and self.tokens[offset + 1].type == TokenDelimiter.LPAREN
        return False

    def _looks_like_direct_type_application(self) -> bool:
        if not self._looks_like_explicit_application():
            return False
        first = self.tokens[self.pos + 2]
        following = self.tokens[self.pos + 3]
        if not (
            first.type != TokenIdentifier.IDENTIFIER
            or str(self._current_token().value)[:1].isupper()
            or following.type in {TokenDelimiter.LBRACKET, TokenDelimiter.COMMA}
        ):
            return False
        return self._looks_like_valid_type_application()

    def _looks_like_valid_type_application(self) -> bool:
        if not self._looks_like_explicit_application():
            return False
        position = self.pos
        if self.tokens[position].type != TokenDelimiter.LBRACKET:
            self.pos += 1
        try:
            self._parse_type_arguments()
        except ParserError:
            return False
        finally:
            self.pos = position
        return True

    def _looks_like_type_arguments(self) -> bool:
        """Return whether current tokens begin a non-empty type argument list."""
        token = self._next_token()
        return token is not None and token.type in TYPE_ANNOTATIONS | {
            TokenIdentifier.IDENTIFIER,
            TokenKeyword.UNION,
            TokenKeyword.ANY,
            TokenKeyword.ALL,
            TokenKeyword.SELF_TYPE,
        }

    def _looks_like_multiple_type_arguments(self) -> bool:
        depth = 0
        parentheses = 0
        for token in self.tokens[self.pos :]:
            if token.type == TokenDelimiter.LBRACKET:
                depth += 1
            elif token.type == TokenDelimiter.RBRACKET:
                depth -= 1
                if depth == 0:
                    return False
            elif token.type == TokenDelimiter.LPAREN:
                parentheses += 1
            elif token.type == TokenDelimiter.RPAREN:
                parentheses -= 1
            elif token.type == TokenDelimiter.COMMA and depth == 1 and parentheses == 0:
                return True
        return False

    def _parse_type(self, *, allow_effects: bool = True) -> ASTNode:
        """Parse a type annotation, including generic form ``list[int32]``.

        Returns:
            ``IDENTIFIER`` node when the annotation is a bare type (scalar,
            custom, or collection without parameters). ``GENERIC_TYPE`` node
            when the annotation is parameterized (e.g. ``list[int32]``,
            ``map[int32, string]``). ``GENERIC_TYPE.children`` carries the
            element (or key, value) type AST.
        """
        token = self._match(
            TYPE_ANNOTATIONS
            | {
                TokenIdentifier.IDENTIFIER,
                TokenKeyword.UNION,
                TokenKeyword.ANY,
                TokenKeyword.ALL,
                TokenKeyword.SELF_TYPE,
            }
        )

        type_name = (
            token.type
            if token.type in TYPE_ANNOTATIONS
            else ("Self" if token.type == TokenKeyword.SELF_TYPE else token.value)
        )
        if not self._accept({TokenDelimiter.LBRACKET}):
            if token.type in {TokenKeyword.ANY, TokenKeyword.ALL}:
                raise ParserError(
                    "Junction types require at least one member type",
                    token.type,
                    token.value,
                    token.line,
                    token.column,
                )
            return ASTNode(type=ASTType.IDENTIFIER, value=type_name, token=token)

        if token.type in {TokenKeyword.ANY, TokenKeyword.ALL}:
            arguments = [self._parse_type()]
            while self._accept({TokenDelimiter.COMMA}):
                arguments.append(self._parse_type())
            self._match({TokenDelimiter.RBRACKET})
            return ASTNode(type=ASTType.JUNCTION_TYPE, value=token.type, children=arguments, token=token)

        if type_name == TokenAnnotationTypes.ARRAY:
            element = self._parse_type()
            self._match({TokenDelimiter.COMMA})
            length = self._expression()
            self._match({TokenDelimiter.RBRACKET})
            return ASTNode(type=ASTType.GENERIC_TYPE, value=type_name, children=[element, length], token=token)

        if type_name == TokenAnnotationTypes.TUPLE and self._accept({TokenDelimiter.RBRACKET}):  # type: ignore[attr-defined]
            return ASTNode(type=ASTType.GENERIC_TYPE, value=type_name, children=[], token=token)
        args = [self._parse_type_argument()]
        while self._accept({TokenDelimiter.COMMA}):
            args.append(self._parse_type_argument())

        self._match({TokenDelimiter.RBRACKET})
        node = ASTNode(type=ASTType.GENERIC_TYPE, value=type_name, children=args, token=token)
        if allow_effects and (type_name == TokenAnnotationTypes.CALLABLE or type_name == "Task"):
            node.metadata["effects"] = self._effect_clause()
        return node

    def _looks_like_generic_type(self) -> bool:
        """Return whether current tokens begin a generic type annotation."""
        token = self._current_token()
        next_token = self._next_token()
        return (
            token is not None
            and token.type
            in TYPE_ANNOTATIONS
            | {
                TokenIdentifier.IDENTIFIER,
                TokenKeyword.UNION,
                TokenKeyword.ANY,
                TokenKeyword.ALL,
                TokenKeyword.SELF_TYPE,
            }
            and next_token is not None
            and next_token.type == TokenDelimiter.LBRACKET
        )


__all__ = ["GenericParserMixin"]
