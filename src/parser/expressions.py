"""Expression grammar for the parser.

``ExpressionParserMixin`` owns the precedence layers, primary and
postfix factors, collection and type literals, the pipe / try
operators, and the type-annotation helpers. It composes on top of
``ParserBase`` via multiple inheritance; statements (and the statement
dispatch in ``ParserBase.parse``) resolve through the public
``Parser`` class.
"""

from typing import Any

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
from src.parser.constants import (
    COMPARISON_OPERATORS,
    COMPOUND_ASSIGNMENT_OPERATORS,
    TERM_OPERATORS,
    TYPE_ANNOTATIONS,
)
from src.parser.schema import (
    ASTFunctionDeclaration,
    ASTNode,
    ASTType,
    ParserError,
)


class ExpressionParserMixin:
    """Expression-level grammar: literals, operators, types, and pipes."""

    def _factor(self) -> ASTNode:
        """Parses the highest-precedence expressions (factors)."""
        token = self._current_token()
        if not token:
            raise ParserError("Unexpected end of input in expression")

        if token.type == TokenLiteral.BYTE:
            self._advance()
            return ASTNode(type=ASTType.BYTE_LITERAL, value=token.value, token=token)

        if token.type == TokenLiteral.INTEGER:
            self._advance()
            return ASTNode(type=ASTType.INTEGER_LITERAL, value=token.value, token=token)

        if token.type in {TokenLiteral.FLOAT}:
            self._advance()
            return ASTNode(type=ASTType.FLOAT_LITERAL, value=token.value, token=token)

        if token.type == TokenLiteral.COMPLEX:
            self._advance()
            return ASTNode(type=ASTType.COMPLEX_LITERAL, value=token.value, token=token)

        if token.type == TokenLiteral.STRING:
            self._advance()
            return ASTNode(type=ASTType.STRING_LITERAL, value=token.value, token=token)

        if token.type == TokenLiteral.BOOLEAN:
            self._advance()
            return ASTNode(type=ASTType.BOOLEAN_LITERAL, value=token.value, token=token)

        if token.type == TokenLiteral.NONE:
            self._advance()
            return ASTNode(type=ASTType.NONE_LITERAL, value=token.value, token=token)

        if token.type == TokenLiteral.ELLIPSIS:
            self._advance()
            return ASTNode(type=ASTType.ELLIPSIS_LITERAL, value=token.value, token=token)

        # Explicit numeric cast. The target is a type token, not a callable.
        cast_types = {
            TokenAnnotationTypes.BYTE,
            TokenAnnotationTypes.INT8,
            TokenAnnotationTypes.INT32,
            TokenAnnotationTypes.INT64,
            TokenAnnotationTypes.FLOAT32,
            TokenAnnotationTypes.FLOAT64,
            TokenAnnotationTypes.COMPLEX,
        }
        if token.type in cast_types and self._next_token() and self._next_token().type == TokenDelimiter.LPAREN:
            self._advance()
            self._match({TokenDelimiter.LPAREN})
            operand = self._expression()
            self._match({TokenDelimiter.RPAREN})
            return ASTNode(type=ASTType.CAST_EXPRESSION, value=token.type, children=[operand], token=token)

        # Function call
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
            and getattr(self._next_token(), "type", None) == TokenDelimiter.LPAREN
        ):
            identifier_token = self._match(
                {
                    TokenIdentifier.IDENTIFIER,
                    TokenIdentifier.PLACEHOLDER,
                    TokenAnnotationTypes.COMPLEX,
                    TokenKeyword.SUPER,
                }
            )
            self._match({TokenDelimiter.LPAREN})
            args = []
            if (token_i := self._current_token()) and token_i.type != TokenDelimiter.RPAREN:
                args.append(self._call_argument())
                while (token_k := self._current_token()) and token_k.type == TokenDelimiter.COMMA:
                    self._match({TokenDelimiter.COMMA})
                    args.append(self._call_argument())
            self._match({TokenDelimiter.RPAREN})
            return ASTNode(
                type=ASTType.CALL_EXPRESSION,
                value=identifier_token.value,
                children=args,
                token=identifier_token,
            )

        # Collection literals
        if token.type == TokenKeyword.MATCH:
            return self._match_expression()

        if token.type == TokenKeyword.TRY:
            return self._try_expression()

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
            return node

        # Identifier / member access
        if token.type in {
            TokenIdentifier.IDENTIFIER,
            TokenIdentifier.PLACEHOLDER,
            TokenKeyword.SELF,
            TokenKeyword.SUPER,
        }:
            self._advance()
            node = ASTNode(type=ASTType.IDENTIFIER, value=token.value, token=token)
            # Chain member access (a.b.c)
            nodes = []
            while _ := self._accept({TokenDelimiter.DOT}):
                member = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER} | TYPE_ANNOTATIONS)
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
                    nodes.append(
                        ASTNode(
                            type=ASTType.CALL_EXPRESSION,
                            value=member.value,
                            children=args,
                            token=member,
                        )
                    )
                else:
                    nodes.append(
                        ASTNode(
                            type=ASTType.CLASS_MEMBER_ACCESS,
                            value=member.value,
                            token=member,
                        )
                    )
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
            self._match({TokenKeyword.LAMBDA, TokenKeywordSpecial.LAMBDA_SPECIAL})

            params: list[Any]
            return_type_token: TokenAnnotationTypes = TokenAnnotationTypes.NONE
            return_type_name = None
            cur = self._current_token()
            if cur is not None and cur.type == TokenOperator.DOUBLE_ARROW:
                # Zero-param curried lambda: `lambda => body`
                params = []
            else:
                params = self._get_wrapped_params()
                if self._accept({TokenOperator.ARROW}):
                    return_type_token, return_type_name = self._define_attribute_type()
            self._match({TokenOperator.DOUBLE_ARROW})

            if (token_n := self._next_token()) and token_n.type == TokenIndentation.INDENT:
                body = self._get_wrapped_block()
            else:
                body = [self._expression()]

            return ASTNode(
                type=ASTType.LAMBDA_EXPRESSION,
                value=ASTFunctionDeclaration(
                    name="<lambda>",
                    params=params,
                    return_type=return_type_token,
                    return_type_name=return_type_name,
                ),
                children=body,
                token=token,
            )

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
                if token_s.type == TokenLiteral.STRING:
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
            # Consume closing backtick
            self._accept({TokenDelimiter.BACKSTICK})
            return ASTNode(type=ASTType.STRING_TEMPLATE, children=segments, token=token)

        raise ParserError("Unexpected token in expression", token.type, token.value, token.line, token.column)

    def _call_argument(self) -> ASTNode:
        """Parse a positional or named call argument."""
        token = self._current_token()
        next_token = self._next_token()
        if (
            token is not None
            and token.type in {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER}
            and next_token is not None
            and next_token.type == TokenOperator.EQUAL
        ):
            self._advance()
            self._match({TokenOperator.EQUAL})
            return ASTNode(
                type=ASTType.NAMED_ARGUMENT,
                value=token.value,
                children=[self._expression()],
                token=token,
            )
        return self._expression()

    def _unary(self) -> ASTNode:
        """Parses unary operators."""
        if (token := self._current_token()) and token.type in {
            TokenKeyword.NOT,
            TokenOperator.MINUS,
            TokenOperator.TILDE,
        }:
            self._advance()
            right = self._unary()
            return ASTNode(
                type=ASTType.UNARY_EXPRESSION,
                value=token.type,
                children=[right],
                token=token,
            )
        node = self._factor()
        if token := self._accept({TokenOperator.INCREMENT, TokenOperator.DECREMENT}):
            return ASTNode(type=ASTType.UNARY_EXPRESSION, value=token.type, children=[node], token=token)
        return node

    def _term(self) -> ASTNode:
        """Parses multiplication, division, and other higher-precedence operators."""
        node = self._unary()

        while (token := self._current_token()) and token.type in TERM_OPERATORS:
            self._advance()
            right = self._unary()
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
        node = self._bitwise_or_expression()

        while True:
            token = self._current_token()
            operator = None
            if (
                token
                and token.type == TokenKeyword.IS
                and self._next_token()
                and self._next_token().type == TokenKeyword.NOT
            ):
                self._advance()
                operator = self._match({TokenKeyword.NOT})
            elif (
                token
                and token.type == TokenKeyword.NOT
                and self._next_token()
                and self._next_token().type == TokenKeyword.IN
            ):
                self._advance()
                operator = self._match({TokenKeyword.IN})
            elif token and token.type in COMPARISON_OPERATORS | {TokenKeyword.IN, TokenKeyword.IS}:
                self._advance()
                operator = token
            else:
                break
            right = self._bitwise_or_expression()
            node = ASTNode(
                type=ASTType.LOGICAL_EXPRESSION,
                value=operator.type,
                children=[node, right],
                token=operator,
            )

        return node

    def _logical_and_expression(self) -> ASTNode:
        """Parses logical AND."""
        node = self._comparison_expression()
        while (token := self._current_token()) and token.type == TokenKeyword.AND:
            self._advance()
            right = self._comparison_expression()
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
            self._get_blocks()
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
        analyzer substitutes the piped value (see 10-pipe-operator.md §11.3).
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
                raise ParserError("Invalid assignment target", node.type, node.value)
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

    def _looks_like_tuple(self) -> bool:
        """True if the tokens inside the current ``(`` form a tuple.

        Looks ahead for a top-level comma (matching paren depth) and stops at
        the first such comma or the matching closing paren, whichever comes
        first. Used from ``_factor`` to disambiguate ``(a, b)`` (tuple) from
        ``(a + b)`` (grouped expression).
        """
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
            elements.append(self._expression())
            while self._accept({TokenDelimiter.COMMA}):
                if (cur := self._current_token()) and cur.type == TokenDelimiter.RBRACKET:
                    break
                elements.append(self._expression())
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


__all__ = ["ExpressionParserMixin"]
