"""Generic type grammar for the parser."""

from typing import Any

from src.lexer import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser.constants import LITERALS_EQUAL_TO_TYPES, TYPE_ANNOTATIONS
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ParserError


def type_place(declared: Any, node: ASTNode) -> ASTNode:
    """Return the place of the type that a parameter, a field, a variable, or a function declares, for an error.

    `node` is the declaration, for a type that no source has.
    """
    token = declared.return_type_token if isinstance(declared, ASTFunctionDeclaration) else declared.type_token
    return node if token is None else ASTNode(ASTType.IDENTIFIER, value=token.value, token=token)


def type_text(node: ASTNode) -> str:
    """Write a type back as the source has it, with one spacing."""
    if node.type == ASTType.NAMED_ARGUMENT:
        return f"{node.value}={type_text(node.children[0])}"
    arguments = ", ".join(map(type_text, node.children))
    if node.type == ASTType.ROW_TYPE:
        tail = f"...{node.metadata['tail'] or ''}" if node.metadata["open"] else ""
        return "{" + ", ".join(filter(None, (arguments, tail))) + "}"
    if node.type == ASTType.ROW_FIELD:
        return f"{node.value}: {arguments}"
    # A built-in type has the name of its token kind as its value.
    name = node.token.value if node.token is not None and node.value == node.token.type else node.value
    return f"{name}[{arguments}]" if arguments else str(name)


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
        """Parse declaration type parameters such as ``[T, E: Sized, K: Hashable & Comparable]``."""
        self._match({TokenDelimiter.LBRACKET})
        parameters = []
        bounds: list[str | ASTNode | None] = []
        while True:
            parameters.append(self._match({TokenIdentifier.IDENTIFIER}).value)
            if self._accept({TokenDelimiter.COLON}):
                bound = self._parse_bound()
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

    def _parse_bound(self) -> ASTNode:
        """Parse one bound, or ``A & B`` as a ``BOUND_LIST`` whose value is its text."""
        bound = self._parse_type()
        bounds = [bound]
        while self._accept({TokenOperator.AMPERSAND}):  # type: ignore[attr-defined]
            bounds.append(self._parse_type())
        if len(bounds) == 1:
            return bound
        text = " & ".join(map(type_text, bounds))
        return ASTNode(type=ASTType.BOUND_LIST, value=text, children=bounds, token=bound.token)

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
            TokenDelimiter.LBRACE,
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
            or following.type in {TokenDelimiter.LBRACKET, TokenDelimiter.COMMA, TokenOperator.EQUAL}
        ):
            return False
        return self._looks_like_valid_type_application()

    def _looks_like_valid_type_application(self) -> bool:
        if not self._looks_like_explicit_application():
            return False
        return self._holds_type_arguments()

    def _holds_type_arguments(self) -> bool:
        """Return whether the brackets after a name hold types; `v['c'.len()]` and `v[{1, 2}.len()]` are indexes."""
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

    def _looks_like_multiple_type_arguments(self) -> bool:
        """Return whether the brackets have a comma, or the `=` of a named argument; an index has neither."""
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
            elif token.type in {TokenDelimiter.COMMA, TokenOperator.EQUAL} and depth == 1 and parentheses == 0:
                return True
        return False

    def _qualified_type_name(self: Any, token: Token) -> str:
        """Read the rest of a type name such as ``fs.File``, whose first part names an imported module."""
        parts = [token.value]
        while token.type == TokenIdentifier.IDENTIFIER and self._accept({TokenDelimiter.DOT}):
            parts.append(self._match({TokenIdentifier.IDENTIFIER}).value)
        return ".".join(parts)

    def _parse_type(self, *, allow_effects: bool = True) -> ASTNode:
        """Parse a type annotation, including generic form ``list[int32]``.

        Returns:
            ``IDENTIFIER`` node when the annotation is a bare type (scalar,
            custom, or collection without parameters). ``GENERIC_TYPE`` node
            when the annotation is parameterized (e.g. ``list[int32]``,
            ``map[int32, string]``). ``GENERIC_TYPE.children`` carries the
            element (or key, value) type AST. ``ROW_TYPE`` node for a row
            type such as ``{ name: string, ... }``.
        """
        current = self._current_token()  # type: ignore[attr-defined]
        if current is not None and current.type == TokenDelimiter.LBRACE:
            return self._parse_row_type()
        if current is not None and type(current.type) is TokenLiteral and current.type in LITERALS_EQUAL_TO_TYPES:
            raise ParserError(
                f"Expected a type but got the literal {current.value!r}",
                current.type,
                current.value,
                current.line,
                current.column,
            )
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
            else ("Self" if token.type == TokenKeyword.SELF_TYPE else self._qualified_type_name(token))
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
            effects = self._effect_clause()
            node.metadata["effects"] = effects or ()
            if effects == ():
                node.metadata["pure"] = True
        return node

    def _parse_row_type(self: Any) -> ASTNode:
        """Parse ``{ label: Type, ... }``, ``{ label: Type }`` or ``{ label: Type, ...R }``."""
        token = self._match({TokenDelimiter.LBRACE})
        fields: list[ASTNode] = []
        is_open = False
        tail: str | None = None
        while not self._accept({TokenDelimiter.RBRACE}):
            current = self._current_token()
            if is_open and current is not None:
                raise ParserError(
                    "A row tail must be the last item", current.type, current.value, current.line, current.column
                )
            if self._accept({TokenLiteral.ELLIPSIS}):
                is_open = True
                name = self._accept({TokenIdentifier.IDENTIFIER})
                tail = name.value if name is not None else None
            else:
                label = self._match({TokenIdentifier.IDENTIFIER})
                self._match({TokenDelimiter.COLON})
                fields.append(
                    ASTNode(type=ASTType.ROW_FIELD, value=label.value, children=[self._parse_type()], token=label)
                )
            if not self._accept({TokenDelimiter.COMMA}):
                self._match({TokenDelimiter.RBRACE})
                break
        if not fields:
            raise ParserError("A row type needs at least one field", token.type, token.value, token.line, token.column)
        return ASTNode(
            type=ASTType.ROW_TYPE, value="<row>", children=fields, token=token, metadata={"open": is_open, "tail": tail}
        )

    def _looks_like_generic_type(self) -> bool:
        """Return whether current tokens begin a generic type annotation or a row type."""
        token = self._current_token()
        next_token = self._next_token()
        if token is not None and token.type == TokenDelimiter.LBRACE:
            return True
        end = self.pos + 1
        while next_token is not None and next_token.type == TokenDelimiter.DOT:
            end += 2
            next_token = self.tokens[end] if end < len(self.tokens) else None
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


__all__ = ["GenericParserMixin", "type_text"]
