"""Expression grammar for the parser.

``ExpressionParserMixin`` owns the precedence layers, primary and
postfix factors, collection and type literals, and the pipe / try
operators. It composes on top of
``ParserBase`` via multiple inheritance; statements (and the statement
dispatch in ``ParserBase.parse``) resolve through the public
``Parser`` class.
"""

from src.lexer import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
)
from src.parser.callables import CallableParserMixin
from src.parser.constants import (
    COMPARISON_OPERATORS,
    COMPOUND_ASSIGNMENT_OPERATORS,
    TERM_OPERATORS,
    TYPE_ANNOTATIONS,
)
from src.parser.schema import (
    ASTNode,
    ASTType,
    ParserError,
)
from src.parser.numeric_literals import NumericLiteralParserMixin

ORDERED_COMPARISON_OPERATORS = {
    TokenOperator.LESS,
    TokenOperator.LESS_EQUAL,
    TokenOperator.GREATER,
    TokenOperator.GREATER_EQUAL,
}


class ExpressionParserMixin(CallableParserMixin, NumericLiteralParserMixin):
    """Expression-level grammar: literals, operators, types, and pipes."""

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
        if (
            token.type == TokenAnnotationTypes.COMPLEX
            and self._next_token()
            and self._next_token().type == TokenDelimiter.LPAREN
        ):
            return self._complex_constructor(token)

        # Explicit numeric cast. The target is a type token, not a callable.
        cast_types = {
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
        if token.type in cast_types and self._next_token() and self._next_token().type == TokenDelimiter.LPAREN:
            self._advance()
            self._match({TokenDelimiter.LPAREN})
            operand = self._expression()
            self._match({TokenDelimiter.RPAREN})
            return ASTNode(type=ASTType.CAST_EXPRESSION, value=token.type, children=[operand], token=token)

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

        # Tuple literal — distinguished from grouped expression by a top-level
        # comma inside the parens (e.g. `(1, 2)` vs `(1 + 2)`).
        if token.type == TokenDelimiter.LPAREN and self._looks_like_tuple():
            return self._tuple_literal()

        # Parenthesized expression
        if token.type == TokenDelimiter.LPAREN:
            self._advance()
            node = self._expression()
            self._match({TokenDelimiter.RPAREN})
            if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
                node.metadata["parenthesized"] = True
            return node

        if token.type == TokenOperator.DOLLAR:
            return self._parse_numeric_value_placeholder(token)

        # Identifier / member access
        if token.type in {
            TokenIdentifier.IDENTIFIER,
            TokenIdentifier.PLACEHOLDER,
            TokenKeyword.SELF,
            TokenKeyword.SUPER,
        }:
            explicit_application = self._looks_like_direct_type_application()
            self._advance()
            node = ASTNode(type=ASTType.IDENTIFIER, value=token.value, token=token)
            if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
                argument = self._next_token()
                argument_is_call = (
                    self.pos + 2 < len(self.tokens) and self.tokens[self.pos + 2].type == TokenDelimiter.LPAREN
                )
                if self._looks_like_type_arguments() and (
                    explicit_application
                    or argument.type != TokenIdentifier.IDENTIFIER
                    and not argument_is_call
                    or self._looks_like_multiple_type_arguments()
                ):
                    node.metadata["type_arguments"] = self._parse_type_arguments()
            # Chain member access (a.b.c)
            nodes = []
            while _ := self._accept({TokenDelimiter.DOT}):
                member = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER} | TYPE_ANNOTATIONS)
                type_arguments = []
                if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
                    if self._looks_like_valid_type_application() or (
                        not self._looks_like_explicit_application()
                        and self._looks_like_type_arguments()
                        and (
                            self._next_token().type != TokenIdentifier.IDENTIFIER
                            or self._looks_like_multiple_type_arguments()
                        )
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
                    if self._current_token() and self._current_token().type == TokenDelimiter.DOT:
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
            while (token_s := self._current_token()) and token_s.type != TokenDelimiter.BACKSTICK:
                if type(token_s.type) is TokenLiteral and token_s.type == TokenLiteral.STRING:
                    self._advance()
                    segments.append(ASTNode(type=ASTType.STRING_LITERAL, value=token_s.value, token=token_s))
                elif token_s.type in {
                    TokenIdentifier.IDENTIFIER,
                    TokenIdentifier.PLACEHOLDER,
                    TokenKeyword.SELF,
                    TokenKeyword.SUPER,
                }:
                    segments.append(self._expression())
                elif token_s.type == TokenLiteral.STRING_TEMPLATE:
                    # Handle raw string templates without interpolation
                    self._advance()
                elif type(token_s.type) is TokenLiteral:
                    segments.append(self._expression())
                else:
                    raise ParserError(
                        "Unexpected token in string template", token_s.type, token_s.value, token_s.line, token_s.column
                    )
            # Consume closing backtick
            self._accept({TokenDelimiter.BACKSTICK})
            return ASTNode(type=ASTType.STRING_TEMPLATE, children=segments, token=token)

        raise ParserError("Unexpected token in expression", token.type, token.value, token.line, token.column)

    def _complex_constructor(self, token: object) -> ASTNode:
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
        """Return whether the current identifier starts a named record literal."""
        next_token = self._next_token()
        if next_token is not None and next_token.type == TokenDelimiter.LBRACE:
            return True
        if next_token is None or next_token.type != TokenDelimiter.LBRACKET:
            return False
        depth = 1
        for offset, token in enumerate(self.tokens[self.pos + 2 :], start=self.pos + 2):
            if token.type == TokenDelimiter.LBRACKET:
                depth += 1
            elif token.type == TokenDelimiter.RBRACKET:
                depth -= 1
                if depth == 0:
                    return offset + 1 < len(self.tokens) and self.tokens[offset + 1].type == TokenDelimiter.LBRACE
        return False

    def _record_literal(self) -> ASTNode:
        """Parse ``Name[T] { field: value }``."""
        name = self._match({TokenIdentifier.IDENTIFIER})
        type_arguments = ()
        if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
            type_arguments = self._parse_type_arguments()
        self._match({TokenDelimiter.LBRACE})
        fields: list[ASTNode] = []
        if self._current_token() and self._current_token().type != TokenDelimiter.RBRACE:
            while True:
                if self._current_token().type == TokenLiteral.ELLIPSIS:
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
        self._match({TokenDelimiter.RBRACE})
        node = ASTNode(type=ASTType.RECORD_LITERAL, value=name.value, children=fields, token=name)
        if type_arguments:
            node.metadata["type_arguments"] = type_arguments
        return node

    def _unary(self) -> ASTNode:
        """Parses unary operators."""
        if (token := self._current_token()) and token.type in {
            TokenKeyword.NOT,
            TokenOperator.MINUS,
            TokenOperator.TILDE,
        }:
            self._advance()
            right = self._unary()
            node = ASTNode(
                type=ASTType.UNARY_EXPRESSION,
                value=token.type,
                children=[right],
                token=token,
            )
            if (
                token.type == TokenOperator.MINUS
                and right.type == ASTType.CUSTOM_NUMERIC_LITERAL
                and not right.metadata.get("parenthesized")
            ):
                node.metadata["negate_custom_payload"] = True
            return node
        node = self._factor()
        while True:
            if self._current_token() and self._current_token().type == TokenOperator.SAFE_DOT:
                node = self._safe_member_expression(node)  # type: ignore[attr-defined]
                continue
            last_member = node
            while last_member.type == ASTType.CLASS_MEMBER_ACCESS and last_member.children:
                last_member = last_member.children[0]
            if token := self._accept({TokenDelimiter.LBRACKET}):
                index = self._expression()
                self._match({TokenDelimiter.RBRACKET})
                node = ASTNode(type=ASTType.INDEX_EXPRESSION, children=[node, index], token=token)
                continue
            if node.type == ASTType.INDEX_EXPRESSION and (token := self._accept({TokenDelimiter.LPAREN})):
                arguments = []
                if self._current_token() and self._current_token().type != TokenDelimiter.RPAREN:
                    arguments.append(self._call_argument())
                    while self._accept({TokenDelimiter.COMMA}):
                        arguments.append(self._call_argument())
                self._match({TokenDelimiter.RPAREN})
                node = ASTNode(
                    type=ASTType.CALL_EXPRESSION,
                    value="__junction_index_call",
                    children=arguments,
                    token=token,
                    metadata={"junction_callable_receiver_expression": node},
                )
                continue
            if (
                self._current_token()
                and self._current_token().type == TokenDelimiter.DOT
                and (
                    node.type
                    in {
                        ASTType.JUNCTION_LITERAL,
                        ASTType.INDEX_EXPRESSION,
                        ASTType.CALL_EXPRESSION,
                        ASTType.COALESCE_EXPRESSION,
                    }
                    or last_member.type == ASTType.CALL_EXPRESSION
                    or node.metadata.get("junction_receiver_expression")
                )
            ):
                self._match({TokenDelimiter.DOT})
                member = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER} | TYPE_ANNOTATIONS)
                type_arguments = ()
                if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
                    if self._looks_like_valid_type_application():
                        type_arguments = self._parse_type_arguments()
                if self._accept({TokenDelimiter.LPAREN}):
                    arguments = []
                    if self._current_token() and self._current_token().type != TokenDelimiter.RPAREN:
                        arguments.append(self._call_argument())
                        while self._accept({TokenDelimiter.COMMA}):
                            arguments.append(self._call_argument())
                    self._match({TokenDelimiter.RPAREN})
                    access = ASTNode(type=ASTType.CALL_EXPRESSION, value=member.value, children=arguments, token=member)
                    if type_arguments:
                        access.metadata["type_arguments"] = type_arguments
                else:
                    access = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=member.value, token=member)
                node = ASTNode(
                    type=ASTType.CLASS_MEMBER_ACCESS,
                    value=f"__junction_receiver_{member.line}_{member.column}",
                    children=[access],
                    token=member,
                    metadata={"junction_receiver_expression": node},
                )
                continue
            break
        if token := self._accept({TokenOperator.INCREMENT, TokenOperator.DECREMENT}):
            return ASTNode(type=ASTType.UNARY_EXPRESSION, value=token.type, children=[node], token=token)
        return node

    def _power_expression(self) -> ASTNode:
        """Parses left-associated exponentiation."""
        node = self._unary()
        while token := self._accept({TokenOperator.POWER}):
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION, value=token.type, children=[node, self._unary()], token=token
            )
        return node

    def _term(self) -> ASTNode:
        """Parses multiplication, division, and remainder."""
        node = self._power_expression()

        while (token := self._current_token()) and token.type in TERM_OPERATORS:
            self._advance()
            right = self._power_expression()
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION,
                value=token.type,
                children=[node, right],
                token=token,
            )

        return node

    def _additive_expression(self) -> ASTNode:
        """Parses addition and subtraction."""
        node = self._term()

        while (token := self._current_token()) and token.type in {
            TokenOperator.PLUS,
            TokenOperator.MINUS,
        }:
            self._advance()
            right = self._term()
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION,
                value=token.type,
                children=[node, right],
                token=token,
            )

        return node

    def _shift_expression(self) -> ASTNode:
        node = self._additive_expression()
        while (token := self._current_token()) and token.type in {
            TokenOperator.SHIFT_LEFT,
            TokenOperator.SHIFT_RIGHT,
        }:
            self._advance()
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION,
                value=token.type,
                children=[node, self._additive_expression()],
                token=token,
            )
        return node

    def _bitwise_and_expression(self) -> ASTNode:
        node = self._shift_expression()
        while token := self._accept({TokenOperator.AMPERSAND}):
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION, value=token.type, children=[node, self._shift_expression()], token=token
            )
        return node

    def _bitwise_xor_expression(self) -> ASTNode:
        node = self._bitwise_and_expression()
        while token := self._accept({TokenOperator.CARET}):
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION,
                value=token.type,
                children=[node, self._bitwise_and_expression()],
                token=token,
            )
        return node

    def _bitwise_or_expression(self) -> ASTNode:
        node = self._bitwise_xor_expression()
        while token := self._accept({TokenOperator.BAR}):
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION,
                value=token.type,
                children=[node, self._bitwise_xor_expression()],
                token=token,
            )
        return node

    def _comparison_expression(self) -> ASTNode:
        """Parses comparison operators."""
        operands = [self._bitwise_or_expression()]
        operators = []
        operator_tokens = []

        while True:
            token = self._current_token()
            if (
                token
                and token.type == TokenKeyword.IS
                and self._next_token()
                and self._next_token().type == TokenKeyword.NOT
            ):
                self._advance()
                self._match({TokenKeyword.NOT})
                operator = "is not"
            elif (
                token
                and token.type == TokenKeyword.NOT
                and self._next_token()
                and self._next_token().type == TokenKeyword.IN
            ):
                self._advance()
                self._match({TokenKeyword.IN})
                operator = "not in"
            elif token and token.type in COMPARISON_OPERATORS | {TokenKeyword.IN, TokenKeyword.IS}:
                self._advance()
                operator = token.type
            else:
                break
            right = self._bitwise_or_expression()
            operands.append(right)
            operators.append(operator)
            operator_tokens.append(token)

        if not operators:
            return operands[0]
        if len(operators) == 1:
            return ASTNode(
                type=ASTType.LOGICAL_EXPRESSION,
                value=operators[0],
                children=operands,
                token=operator_tokens[0],
            )

        invalid_index = next(
            (index for index, operator in enumerate(operators) if operator not in ORDERED_COMPARISON_OPERATORS),
            None,
        )
        if invalid_index is not None:
            token = operator_tokens[invalid_index]
            raise ParserError(
                "Only ordered comparison operators can be chained",
                str(token.type),
                token.value,
                token.line,
                token.column,
            )

        return ASTNode(
            type=ASTType.CHAINED_COMPARISON_EXPRESSION,
            value=tuple(operators),
            children=operands,
            token=operator_tokens[0],
            metadata={"operator_tokens": tuple(operator_tokens)},
        )

    def _logical_and_expression(self) -> ASTNode:
        """Parses logical AND."""
        node = self._coalesce_expression()  # type: ignore[attr-defined]
        while (token := self._current_token()) and token.type == TokenKeyword.AND:
            self._advance()
            right = self._coalesce_expression()  # type: ignore[attr-defined]
            node = ASTNode(
                type=ASTType.LOGICAL_EXPRESSION,
                value=TokenKeyword.AND,
                children=[node, right],
                token=token,
            )
        return node

    def _logical_or_expression(self) -> ASTNode:
        """Parses logical OR."""
        node = self._logical_and_expression()
        while (token := self._current_token()) and token.type == TokenKeyword.OR:
            self._advance()
            right = self._logical_and_expression()
            node = ASTNode(
                type=ASTType.LOGICAL_EXPRESSION,
                value=TokenKeyword.OR,
                children=[node, right],
                token=token,
            )
        return node

    def _ternary_expression(self) -> ASTNode:
        """Parse ternary expressions: condition ? true_expr : false_expr.

        Layout tokens between `?`, `:`, and operands are consumed but not
        emitted. TERNARY_EXPRESSION.children contains only the operands
        (no NEWLINE / INDENT siblings).
        """
        node = self._range_expression()

        if ternary_token := self._accept({TokenOperator.QUESTION}):
            self._get_blocks()
            true_expr = self._expression()
            self._get_blocks()
            self._match({TokenDelimiter.COLON})
            self._get_blocks()
            false_expr = self._expression()
            return ASTNode(
                type=ASTType.TERNARY_EXPRESSION,
                children=[node, true_expr, false_expr],
                token=ternary_token,
            )

        return node

    def _range_expression(self) -> ASTNode:
        """Parse range expressions: start..end or start..=end.

        Range operators bind looser than arithmetic (so `0..n+1` is
        `RANGE(0, n+1)`) but tighter than ternary / assignment. Both bounds
        are parsed as `_logical_or_expression` chains. The result node
        stores `value = TokenOperator.RANGE | RANGE_INCLUSIVE` so consumers
        can tell exclusive from inclusive without inspecting the lexeme.
        """
        node = self._logical_or_expression()
        while (token := self._current_token()) and token.type in {
            TokenOperator.RANGE,
            TokenOperator.RANGE_INCLUSIVE,
        }:
            self._advance()
            end = self._logical_or_expression()
            node = ASTNode(
                type=ASTType.RANGE_EXPRESSION,
                value=token.type,
                children=[node, end],
                token=token,
            )
        return node

    def _pipe_expression(self, lhs: ASTNode) -> ASTNode:
        """Parse pipe expressions: expr |> func |> func.

        ``lhs`` is the already-parsed pipe value; the chain stays
        left-nested so `a |> b |> c` is PIPE_EXPRESSION(PIPE_EXPRESSION(a, b), c).
        """
        node = lhs
        while (token_s := self._accept({TokenOperator.PIPE})) is not None:
            rhs = self._pipe_rhs(node)
            node = ASTNode(type=ASTType.PIPE_EXPRESSION, children=[node, rhs], token=token_s)
        return node

    def _pipe_rhs(self, lhs: ASTNode) -> ASTNode:
        """Parse the RHS of `|>`.

        Accepts three shapes:
        - IDENTIFIER followed by LPAREN -> function call form `f(a, b)`
        - IDENTIFIER                    -> simple identifier form `f`
        - PLACEHOLDER (`_`)             -> placeholder expression form
        Rejects anything else, and rejects the implicit-rebind form where the
        RHS identifier shadows the LHS identifier without `_`.
        """
        current = self._current_token()
        if current is None:
            raise ParserError("Pipe RHS expected before end of input", None, None, None, None)

        # `|> f(a, b)`  -> f(value, a, b). The first token is `f`, not `(`,
        # so we must look ahead one token to disambiguate.
        if (
            current.type == TokenIdentifier.IDENTIFIER
            and self._next_token() is not None
            and self._next_token().type == TokenDelimiter.LPAREN
        ):
            return self._factor()  # CALL_EXPRESSION path handles `f(...)`

        # `|> _ op rhs`  -> value op rhs
        if current.type == TokenIdentifier.PLACEHOLDER:
            return self._placeholder_expression()

        # `|> f`  -> f(value)  (and reject implicit rebind)
        if current.type == TokenIdentifier.IDENTIFIER:
            fn_tok = self._match({TokenIdentifier.IDENTIFIER})
            if isinstance(lhs, ASTNode) and lhs.type == ASTType.IDENTIFIER and lhs.value == fn_tok.value:
                raise ParserError(
                    f"Implicit rebind of '{fn_tok.value}' in pipe RHS; use '_' placeholder",
                    current.type,
                    current.value,
                    current.line,
                    current.column,
                )
            return ASTNode(type=ASTType.IDENTIFIER, value=fn_tok.value, token=fn_tok)

        raise ParserError(
            "Pipe RHS must be identifier, function call, or placeholder expression",
            current.type,
            current.value,
            current.line,
            current.column,
        )

    def _placeholder_expression(self) -> ASTNode:
        """Parse the RHS of `|> _` — a binary/logical expression whose `_`
        operand refers to the piped value.

        Parses at pipe/assignment precedence so chained pipes stay
        left-nested. The `_` stays as an IDENTIFIER node at AST level; the
        analyzer substitutes the piped value (see 011-pipe.md §11.3).
        """
        return self._logical_or_expression()

    def _expression(self) -> ASTNode:
        """Parses a full expression: assignment, then an optional pipe chain."""

        node = self._assignment_expression()

        if (token := self._current_token()) and token.type == TokenOperator.PIPE:
            return self._pipe_expression(node)

        return node

    def _assignment_expression(self) -> ASTNode:
        """Parse assignment expressions."""
        node = self._ternary_expression()

        if token := self._accept({TokenOperator.EQUAL, TokenOperator.WALRUS} | COMPOUND_ASSIGNMENT_OPERATORS):
            value = self._expression()
            if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                position = node.token or token
                raise ParserError("Invalid assignment target", node.type, node.value, position.line, position.column)
            return ASTNode(type=ASTType.ASSIGNMENT_EXPRESSION, children=[node, value], token=token)

        return node

    def _try_expression(self) -> ASTNode:
        """Parse expression-level error propagation with ``try expr``."""
        token = self._match({TokenKeyword.TRY})
        return ASTNode(type=ASTType.TRY_EXPRESSION, children=[self._expression()], token=token)

    def _has_expression_ahead(self) -> bool:
        """True if the next token can start an expression (not layout/closing)."""
        tok = self._current_token()
        if tok is None:
            return False
        if tok.type in {TokenIndentation.NEWLINE}:
            return False
        return tok.type not in {TokenDelimiter.RPAREN, TokenDelimiter.COMMA, TokenDelimiter.COLON}

    def _define_attribute_type(self) -> tuple[TokenAnnotationTypes, str | None]:
        """Parse the type annotation that follows a ``:``.

        The lexer canonicalizes aliases (``int`` -> ``INT32``), so the token
        type itself is the canonical ``TokenAnnotationTypes`` member. Custom
        types (``: Person``) map to ``OBJECT`` and the declared name is
        returned alongside so the analyzer can resolve the class later.
        A missing annotation after ``:`` is a syntax error. The ``_``
        placeholder is rejected: ``let x: _ = 1`` is not a type annotation.

        Returns:
            ``(annotation, custom_name)`` — ``custom_name`` is the declared
            identifier for custom types, else ``None``.
        """
        type_token = self._accept(
            {TokenIdentifier.IDENTIFIER, TokenKeyword.UNION, TokenKeyword.SELF_TYPE} | self._ast_type_annotations
        )
        if type_token is None:
            token = self._current_token()
            if token is not None and token.type == TokenIdentifier.PLACEHOLDER:
                raise ParserError(
                    "Placeholder '_' is not a valid type annotation",
                    token.type,
                    token.value,
                    token.line,
                    token.column,
                )
            raise ParserError(
                "Expected type annotation after ':'",
                token.type if token else None,
                token.value if token else None,
                token.line if token else None,
                token.column if token else None,
            )
        if type_token.type in {TokenIdentifier.IDENTIFIER, TokenKeyword.SELF_TYPE}:
            # Custom type: OBJECT annotation, keep the declared name.
            return (
                TokenAnnotationTypes.OBJECT,
                "Self" if type_token.type == TokenKeyword.SELF_TYPE else type_token.value,
            )
        if isinstance(type_token.type, TokenAnnotationTypes):
            return type_token.type, None
        return TokenAnnotationTypes[type_token.value.upper()], None

    def _looks_like_tuple(self) -> bool:
        """True if the tokens inside the current ``(`` form a tuple.

        Looks ahead for a top-level comma (matching paren depth) and stops at
        the first such comma or the matching closing paren, whichever comes
        first. Used from ``_factor`` to disambiguate ``(a, b)`` (tuple) from
        ``(a + b)`` (grouped expression).
        """
        if self._next_token() and self._next_token().type == TokenDelimiter.RPAREN:  # type: ignore[attr-defined]
            return True
        depth = 0
        for token in self.tokens[self.pos :]:
            if token.type == TokenDelimiter.LPAREN:
                depth += 1
            elif token.type == TokenDelimiter.RPAREN:
                depth -= 1
                if depth == 0:
                    return False
            elif depth == 1 and token.type == TokenDelimiter.COMMA:
                return True
        return False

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

    def _tuple_literal(self) -> ASTNode:
        """Parse ``(a, b, c)`` as a ``TUPLE_LITERAL`` node.

        Assumes ``_looks_like_tuple()`` returned True (commas present at the
        top level inside the current paren group).
        """
        token = self._match({TokenDelimiter.LPAREN})
        if self._accept({TokenDelimiter.RPAREN}):  # type: ignore[attr-defined]
            return ASTNode(type=ASTType.TUPLE_LITERAL, children=[], token=token)
        elements = [self._expression()]
        while self._accept({TokenDelimiter.COMMA}):
            if (cur := self._current_token()) and cur.type == TokenDelimiter.RPAREN:
                break
            elements.append(self._expression())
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


__all__ = ["CallableParserMixin", "ExpressionParserMixin"]
