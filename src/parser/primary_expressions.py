"""Primary expressions and collection literals."""

from src.lexer import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
)
from src.lexer.scanners import match_string_interpolation_internals
from src.parser.base import ParserBase
from src.parser.callables import CallableParserMixin
from src.parser.constants import MEMBER_NAMES
from src.parser.matrices import MatrixLiteralParserMixin
from src.parser.numeric_literals import NumericLiteralParserMixin
from src.parser.schema import ASTNode, ASTType, ParserError

_CAST_TYPES = {
    TokenAnnotationTypes.BYTE,
    TokenAnnotationTypes.INT8,
    TokenAnnotationTypes.INT32,
    TokenAnnotationTypes.INT64,
    TokenAnnotationTypes.FLOAT32,
    TokenAnnotationTypes.FLOAT64,
    TokenAnnotationTypes.STRING,
    TokenAnnotationTypes.CHAR,
    TokenAnnotationTypes.BOOL,
}
_SCALAR_TYPES = _CAST_TYPES | {TokenAnnotationTypes.COMPLEX}
_GENERIC_TYPES = {
    TokenAnnotationTypes.ARRAY,
    TokenAnnotationTypes.LIST,
    TokenAnnotationTypes.SET,
    TokenAnnotationTypes.MAP,
    TokenAnnotationTypes.TUPLE,
}


class PrimaryExpressionParserMixin(
    CallableParserMixin, NumericLiteralParserMixin, MatrixLiteralParserMixin, ParserBase
):
    """Parse factors and their literal forms."""

    def _own_class_before_member(self, token: Token) -> ASTNode:
        """Parse `Self` before a member of the class: `Self.make()` is `Box[T].make()` in a class `Box[T]`."""
        self._advance()
        following = self._current_token()
        if self._own_class is None or following is None or following.type != TokenDelimiter.DOT:
            raise ParserError(
                "'Self' is no value: only a static member can follow it, as in `Self.default()`"
                if self._own_class is not None
                else "'Self' names the class around it, and there is none here",
                token.type,
                token.value,
                token.line,
                token.column,
            )
        name, parameters = self._own_class
        arguments = [ASTNode(ASTType.IDENTIFIER, parameter, token=token) for parameter in parameters]
        return ASTNode(
            ASTType.IDENTIFIER, name, token=token, metadata={"type_arguments": arguments} if arguments else {}
        )

    def _names_type_member(self, token: Token) -> bool:
        """Tell whether a type of the language starts a member access, as in `int32.default()` or `list[T].default()`."""
        following = getattr(self._next_token(), "type", None)
        return type(token.type) is TokenAnnotationTypes and (
            following == TokenDelimiter.DOT
            and token.type in _SCALAR_TYPES
            or following == TokenDelimiter.LBRACKET
            and token.type in _GENERIC_TYPES
        )

    def _type_before_member(self, token: Token) -> ASTNode:
        """Parse the type before a member. Its name is that of the node, and its type arguments are in the metadata."""
        arguments = tuple(self._parse_type().children)  # type: ignore[attr-defined]
        if (current := self._current_token()) is None or current.type != TokenDelimiter.DOT:
            raise ParserError(
                f"Expected a member after the type '{token.value}'", token.type, token.value, token.line, token.column
            )
        return ASTNode(
            ASTType.IDENTIFIER, token.value, token=token, metadata={"type_arguments": arguments} if arguments else {}
        )

    def _factor(self) -> ASTNode:
        """Parses the highest-precedence expressions (factors)."""
        token = self._current_token()
        if not token:
            raise ParserError("Unexpected end of input in expression")

        # TokenAnnotationTypes shares several member values with TokenLiteral
        # (BYTE, COMPLEX, STRING, NONE, ELLIPSIS all collide). Compare by enum
        # class to keep the literal branch from swallowing annotation tokens.
        token_type_class = type(token.type)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.BYTE:
            self._advance()
            return ASTNode(type=ASTType.BYTE_LITERAL, value=token.value, token=token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.CHAR:
            self._advance()
            return ASTNode(type=ASTType.CHAR_LITERAL, value=token.value, token=token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.CUSTOM_NUMERIC:
            return self._parse_custom_numeric_literal(token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.INTEGER:
            self._advance()
            return ASTNode(type=ASTType.INTEGER_LITERAL, value=token.value, token=token)

        if token_type_class is TokenLiteral and token.type in {TokenLiteral.FLOAT}:
            self._advance()
            return ASTNode(type=ASTType.FLOAT_LITERAL, value=token.value, token=token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.COMPLEX:
            self._advance()
            return ASTNode(type=ASTType.COMPLEX_LITERAL, value=token.value, token=token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.STRING:
            self._advance()
            return ASTNode(type=ASTType.STRING_LITERAL, value=token.value, token=token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.BOOLEAN:
            self._advance()
            return ASTNode(type=ASTType.BOOLEAN_LITERAL, value=token.value, token=token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.NONE:
            self._advance()
            return ASTNode(type=ASTType.NONE_LITERAL, value=None, token=token)

        if token_type_class is TokenLiteral and token.type == TokenLiteral.ELLIPSIS:
            self._advance()
            return ASTNode(type=ASTType.ELLIPSIS_LITERAL, value=token.value, token=token)

        # Complex has constructor semantics in addition to ordinary casts.
        next_token = self._next_token()
        followed_by_parenthesis = next_token is not None and next_token.type == TokenDelimiter.LPAREN
        if token.type == TokenAnnotationTypes.COMPLEX and followed_by_parenthesis:
            return self._complex_constructor(token)

        # Explicit numeric cast. The target is a type token, not a callable.
        if token.type in _CAST_TYPES and followed_by_parenthesis:
            self._advance()
            self._match({TokenDelimiter.LPAREN})
            operand = self._expression()
            self._match({TokenDelimiter.RPAREN})
            return ASTNode(type=ASTType.CAST_EXPRESSION, value=token.type, children=[operand], token=token)

        if self._starts_matrix_literal(token):
            return self._matrix_literal()

        # Function call, optionally preceded by explicit type arguments.
        if token.type == TokenIdentifier.IDENTIFIER and self._looks_like_record_literal():
            return self._record_literal()
        if (
            (token_m := self._current_token())
            and token_m.type
            in {
                TokenIdentifier.IDENTIFIER,
                TokenIdentifier.PLACEHOLDER,
                TokenAnnotationTypes.COMPLEX,
                TokenKeyword.SUPER,
            }
            and self._next_token()
            and (
                getattr(self._next_token(), "type", None) == TokenDelimiter.LPAREN
                or self._looks_like_direct_type_application()
            )
        ):
            return self._call_expression()

        # Collection literals
        if token.type == TokenKeyword.MATCH:
            return self._match_expression()

        if token.type == TokenKeyword.TRY:
            return self._try_expression()

        if token.type == TokenKeyword.AWAIT:
            return self._await_expression()

        if token.type == TokenKeyword.ASYNC and getattr(self._next_token(), "type", None) in {
            TokenKeyword.LAMBDA,
            TokenKeywordSpecial.LAMBDA_SPECIAL,
        }:
            raise ParserError(
                "Async lambdas are not supported; declare a local async fn",
                token.type,
                token.value,
                token.line,
                token.column,
            )

        if token.type == TokenKeyword.PERFORM:
            return self._perform_expression()

        if token.type == TokenKeyword.HANDLE:
            return self._handler_expression()

        if token.type in {TokenKeyword.RESUME, TokenKeyword.ABORT}:
            return self._effect_action()

        if token.type == TokenOperator.EXCLAMATION:
            return self._array_literal()

        if token.type == TokenDelimiter.LBRACKET:
            return self._list_literal()

        if token.type == TokenDelimiter.LBRACE:
            return self._set_or_map_literal()

        if token.type == TokenDelimiter.LPAREN:
            return self._parenthesized_expression()

        if token.type == TokenOperator.DOLLAR:
            return self._parse_numeric_value_placeholder(token)

        # Identifier / member access
        names_type = self._names_type_member(token)
        if names_type or token.type in {
            TokenIdentifier.IDENTIFIER,
            TokenIdentifier.PLACEHOLDER,
            TokenKeyword.SELF,
            TokenKeyword.SELF_TYPE,
            TokenKeyword.SUPER,
        }:
            explicit_application = not names_type and self._looks_like_direct_type_application()
            if names_type:
                node = self._type_before_member(token)
            elif token.type == TokenKeyword.SELF_TYPE:
                node = self._own_class_before_member(token)
            else:
                self._advance()
                node = ASTNode(type=ASTType.IDENTIFIER, value=token.value, token=token)
            if (current := self._current_token()) and current.type == TokenDelimiter.LBRACKET:
                argument = self._next_token()
                if explicit_application or (
                    (
                        argument is not None
                        and argument.type != TokenIdentifier.IDENTIFIER
                        or self._looks_like_multiple_type_arguments()
                    )
                    and self._holds_type_arguments()  # type: ignore[attr-defined]
                ):
                    node.metadata["type_arguments"] = self._parse_type_arguments()
            # Chain member access (a.b.c)
            nodes = []
            while _ := self._accept({TokenDelimiter.DOT}):
                member = self._match(MEMBER_NAMES)
                type_arguments: tuple[ASTNode, ...] = ()
                if (current := self._current_token()) and current.type == TokenDelimiter.LBRACKET:
                    type_argument = self._next_token()
                    if self._looks_like_valid_type_application() or (
                        not self._looks_like_explicit_application()
                        and (
                            (type_argument is not None and type_argument.type != TokenIdentifier.IDENTIFIER)
                            or self._looks_like_multiple_type_arguments()
                        )
                        and self._holds_type_arguments()  # type: ignore[attr-defined]
                    ):
                        type_arguments = self._parse_type_arguments()
                if (token_n := self._current_token()) and token_n.type == TokenDelimiter.LPAREN:
                    # Function call on member
                    self._match({TokenDelimiter.LPAREN})
                    args = []
                    if (token_i := self._current_token()) and token_i.type != TokenDelimiter.RPAREN:
                        args.append(self._call_argument())
                        while (token_k := self._current_token()) and token_k.type == TokenDelimiter.COMMA:
                            self._match({TokenDelimiter.COMMA})
                            args.append(self._call_argument())
                    self._match({TokenDelimiter.RPAREN})
                    call = ASTNode(
                        type=ASTType.CALL_EXPRESSION,
                        value=member.value,
                        children=args,
                        token=member,
                    )
                    if type_arguments:
                        call.metadata["type_arguments"] = tuple(type_arguments)
                    nodes.append(call)
                    if (current := self._current_token()) and current.type == TokenDelimiter.DOT:
                        break
                else:
                    access = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=member.value, token=member)
                    if type_arguments:
                        access.metadata["type_arguments"] = tuple(type_arguments)
                    nodes.append(access)
            # Chain tree building for member access
            if nodes:
                node_tree = node
                for n in nodes:
                    node_tree.children = [n]
                    node_tree = n

                first = nodes[0]
                return ASTNode(
                    type=ASTType.CLASS_MEMBER_ACCESS,
                    value=node.value,
                    children=[first],
                    token=node.token,
                    metadata=node.metadata,
                )
            return node

        # Lambda expression. The curried form `lambda => body` has zero params
        # ; the curried form `lambda x => body` has one, etc. The
        # parenthesized form `lambda (x, y) => body` goes through
        # `_get_wrapped_params` after a leading `(` (handled by the call
        # dispatch above). We peek for `=>` to know which case we are in.
        if token.type in {TokenKeyword.LAMBDA, TokenKeywordSpecial.LAMBDA_SPECIAL}:
            return self._lambda_expression(token)

        # String Template
        if token.type == TokenDelimiter.BACKSTICK:
            """
            String template parsing can be added here
            `Hello {user.name}, today is {date.now()}`
            The tokens that we receive are:
            [
                BACKSTICK,
                STRING_TEMPLATE(Hello {user.name}, today is {date.now()}),
                IDENTIFIER(user.name),
                IDENTIFIER(date.now),
                BACKSTICK
            ]
            Output AST:
            StringTemplate
            ├── StringLiteral("Hello ")
            ├── ClassMemberAccess
            │   ├── Identifier("user")
            │   └── Identifier("name")
            ├── StringLiteral(", today is ")
            └── CallExpression
                ├── Identifier("date")
                └── Identifier("now")
            """
            self._advance()
            segments: list[ASTNode] = []
            body = self._match({TokenLiteral.STRING_TEMPLATE})
            for text, _, is_raw_string in match_string_interpolation_internals(body.value) or [("", 0, True)]:
                if not is_raw_string:
                    segments.append(self._expression())
                    following = self._current_token()
                    if following is not None and following.type not in {TokenLiteral.STRING, TokenDelimiter.BACKSTICK}:
                        raise ParserError(
                            "Unexpected token in string template",
                            following.type,
                            following.value,
                            following.line,
                            following.column,
                        )
                    continue
                literal = self._match({TokenLiteral.STRING})
                if text or not body.value:
                    segments.append(ASTNode(type=ASTType.STRING_LITERAL, value=literal.value, token=literal))
            # Consume closing backtick
            self._accept({TokenDelimiter.BACKSTICK})
            return ASTNode(type=ASTType.STRING_TEMPLATE, children=segments, token=token)

        if error := self._reserved_keyword_error(token):
            raise error
        raise ParserError("Unexpected token in expression", token.type, token.value, token.line, token.column)

    def _complex_constructor(self, token: Token) -> ASTNode:
        """Parse complex components and normalize them to real then imag."""
        self._advance()
        self._match({TokenDelimiter.LPAREN})
        current = self._current_token()
        if current is not None and current.type == TokenDelimiter.RPAREN:
            raise ParserError(
                "complex requires at least one component", current.type, current.value, current.line, current.column
            )

        arguments = [self._call_argument()]
        while (current := self._current_token()) and current.type == TokenDelimiter.COMMA:
            self._match({TokenDelimiter.COMMA})
            arguments.append(self._call_argument())
        self._match({TokenDelimiter.RPAREN})

        named = [argument for argument in arguments if argument.type == ASTType.NAMED_ARGUMENT]
        positional = [argument for argument in arguments if argument.type != ASTType.NAMED_ARGUMENT]
        if named and positional:
            raise ParserError("complex cannot mix positional and named components", token.type, token.value)
        if positional:
            if len(positional) > 2:
                raise ParserError("complex accepts at most two components", token.type, token.value)
            components = positional + [self._zero_float()] * (2 - len(positional))
        else:
            components = [self._zero_float(), self._zero_float()]
            for argument in named:
                if argument.value not in {"real", "imag"}:
                    raise ParserError(f"unknown complex component: {argument.value}", token.type, argument.value)
                index = 0 if argument.value == "real" else 1
                if components[index].token is not None:
                    raise ParserError(f"duplicate complex component: {argument.value}", token.type, argument.value)
                components[index] = argument.children[0]

        return ASTNode(type=ASTType.CAST_EXPRESSION, value=token.type, children=components, token=token)

    @staticmethod
    def _zero_float() -> ASTNode:
        return ASTNode(type=ASTType.FLOAT_LITERAL, value="0.0", token=None)

    def _looks_like_record_literal(self) -> bool:
        """Return whether the current identifier starts a named record literal, such as ``Enum[T].Variant { ... }``."""
        position = self._after_member_names(self.pos + 1)
        if self._type_at(position) == TokenDelimiter.LBRACKET:
            depth = 0
            while position < len(self.tokens):
                kind = self.tokens[position].type
                position += 1
                if kind == TokenDelimiter.LBRACKET:
                    depth += 1
                elif kind == TokenDelimiter.RBRACKET:
                    depth -= 1
                    if depth == 0:
                        break
            position = self._after_member_names(position)
        return self._type_at(position) == TokenDelimiter.LBRACE

    def _after_member_names(self, position: int) -> int:
        while (
            self._type_at(position) == TokenDelimiter.DOT and self._type_at(position + 1) == TokenIdentifier.IDENTIFIER
        ):
            position += 2
        return position

    def _type_at(self, position: int) -> object:
        return self.tokens[position].type if position < len(self.tokens) else None

    def _record_literal(self) -> ASTNode:
        """Parse ``Name[T] { field: value }``, or ``module.Enum[T].Variant { field: value }``."""
        name = self._match({TokenIdentifier.IDENTIFIER})
        path = [name.value]
        type_arguments: tuple[ASTNode, ...] = ()
        while self._type_at(self.pos) != TokenDelimiter.LBRACE:
            if self._accept({TokenDelimiter.DOT}):
                path.append(self._match({TokenIdentifier.IDENTIFIER}).value)
            else:
                type_arguments = self._parse_type_arguments()
        self._match({TokenDelimiter.LBRACE})
        fields: list[ASTNode] = []
        current = self._current_token()
        if current is not None and current.type != TokenDelimiter.RBRACE:
            while current is not None:
                if current.type == TokenLiteral.ELLIPSIS:
                    fields.append(self._list_literal_element())  # type: ignore[attr-defined]
                else:
                    field = self._match({TokenIdentifier.IDENTIFIER})
                    self._match({TokenDelimiter.COLON})
                    fields.append(
                        ASTNode(
                            type=ASTType.NAMED_ARGUMENT, value=field.value, children=[self._expression()], token=field
                        )
                    )
                if not self._accept({TokenDelimiter.COMMA}):
                    break
                current = self._current_token()
                if current is not None and current.type == TokenDelimiter.RBRACE:
                    break
        self._match({TokenDelimiter.RBRACE})
        node = ASTNode(type=ASTType.RECORD_LITERAL, value=".".join(path), children=fields, token=name)
        if type_arguments:
            node.metadata["type_arguments"] = type_arguments
        return node

    def _list_literal(self) -> ASTNode:
        """Parse ``[a, b, c]`` as a ``LIST_LITERAL`` node."""
        token = self._match({TokenDelimiter.LBRACKET})
        elements: list[ASTNode] = []
        if (cur := self._current_token()) and cur.type != TokenDelimiter.RBRACKET:
            elements.append(self._list_literal_element())  # type: ignore[attr-defined]
            while self._accept({TokenDelimiter.COMMA}):
                if (cur := self._current_token()) and cur.type == TokenDelimiter.RBRACKET:
                    break
                elements.append(self._list_literal_element())  # type: ignore[attr-defined]
        self._match({TokenDelimiter.RBRACKET})
        return ASTNode(type=ASTType.LIST_LITERAL, children=elements, token=token)

    def _array_literal(self) -> ASTNode:
        """Parse ``![a, b, c]`` as an ``ARRAY_LITERAL`` node."""
        token = self._match({TokenOperator.EXCLAMATION})
        self._match({TokenDelimiter.LBRACKET})
        elements: list[ASTNode] = []
        if (cur := self._current_token()) and cur.type != TokenDelimiter.RBRACKET:
            elements.append(self._expression())
            while self._accept({TokenDelimiter.COMMA}):
                if (cur := self._current_token()) and cur.type == TokenDelimiter.RBRACKET:
                    break
                elements.append(self._expression())
        self._match({TokenDelimiter.RBRACKET})
        return ASTNode(type=ASTType.ARRAY_LITERAL, children=elements, token=token)

    def _parenthesized_expression(self) -> ASTNode:
        """Parse a grouped expression, or a tuple if empty or comma-separated."""
        token = self._match({TokenDelimiter.LPAREN})
        if self._accept({TokenDelimiter.RPAREN}):
            return ASTNode(type=ASTType.TUPLE_LITERAL, children=[], token=token)

        first = self._expression()
        if not self._accept({TokenDelimiter.COMMA}):
            self._match({TokenDelimiter.RPAREN})
            if first.type == ASTType.CUSTOM_NUMERIC_LITERAL:
                first.metadata["parenthesized"] = True
            return first

        elements = [first]
        while (cur := self._current_token()) and cur.type != TokenDelimiter.RPAREN:
            elements.append(self._expression())
            if not self._accept({TokenDelimiter.COMMA}):
                break
        self._match({TokenDelimiter.RPAREN})
        return ASTNode(type=ASTType.TUPLE_LITERAL, children=elements, token=token)

    def _set_or_map_literal(self) -> ASTNode:
        """Parse ``{...}`` as a ``SET_LITERAL`` or ``MAP_LITERAL`` node.

        Disambiguated by the presence of a top-level ``:`` between the first
        expression and the second: a map literal. ``{}`` is an empty set.
        """
        token = self._match({TokenDelimiter.LBRACE})

        if self._accept({TokenDelimiter.RBRACE}):
            return ASTNode(type=ASTType.SET_LITERAL, children=[], token=token)

        first = self._expression()

        if self._accept({TokenDelimiter.COLON}):
            value = self._expression()
            entries = [ASTNode(type=ASTType.MAP_ENTRY, children=[first, value], token=first.token)]
            while self._accept({TokenDelimiter.COMMA}):
                if (cur := self._current_token()) and cur.type == TokenDelimiter.RBRACE:
                    break
                key = self._expression()
                self._match({TokenDelimiter.COLON})
                value = self._expression()
                entries.append(ASTNode(type=ASTType.MAP_ENTRY, children=[key, value], token=key.token))
            self._match({TokenDelimiter.RBRACE})
            return ASTNode(type=ASTType.MAP_LITERAL, children=entries, token=token)

        elements = [first]
        while self._accept({TokenDelimiter.COMMA}):
            if (cur := self._current_token()) and cur.type == TokenDelimiter.RBRACE:
                break
            elements.append(self._expression())
        self._match({TokenDelimiter.RBRACE})
        return ASTNode(type=ASTType.SET_LITERAL, children=elements, token=token)
