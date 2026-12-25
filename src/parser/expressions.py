"""Expression grammar for the parser.

``ExpressionParserMixin`` owns the precedence layers, postfix expressions,
type annotations, and the pipe / try operators. It composes on top of
``ParserBase`` via multiple inheritance; statements (and the statement
dispatch in ``ParserBase.parse``) resolve through the public
``Parser`` class.
"""

from collections.abc import Callable

from src.lexer import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser.callables import CallableParserMixin
from src.parser.constants import (
    COMPARISON_OPERATORS,
    COMPOUND_ASSIGNMENT_OPERATORS,
    TERM_OPERATORS,
    MEMBER_NAMES,
    LITERALS_EQUAL_TO_TYPES,
    TYPE_ANNOTATIONS,
)
from src.parser.primary_expressions import PrimaryExpressionParserMixin
from src.parser.schema import (
    ASTNode,
    ASTType,
    ParserError,
)

ORDERED_COMPARISON_OPERATORS = {
    TokenOperator.LESS,
    TokenOperator.LESS_EQUAL,
    TokenOperator.GREATER,
    TokenOperator.GREATER_EQUAL,
}


class ExpressionParserMixin(PrimaryExpressionParserMixin):
    """Expression-level grammar: operators, types, and pipes."""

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
        if token := self._accept({TokenKeyword.COMPTIME}):
            self._ast["uses_comptime"] = True
            return ASTNode(type=ASTType.COMPTIME_EXPRESSION, children=[self._unary()], token=token)
        return self._power_expression()

    def _postfix_expression(self) -> ASTNode:
        node = self._factor()
        while True:
            if (current := self._current_token()) and current.type == TokenOperator.SAFE_DOT:
                node = self._safe_member_expression(node)  # type: ignore[attr-defined]
                continue
            if token := self._accept({TokenDelimiter.LBRACKET}):
                index = self._expression()
                self._match({TokenDelimiter.RBRACKET})
                node = ASTNode(type=ASTType.INDEX_EXPRESSION, children=[node, index], token=token)
                continue
            if node.type == ASTType.INDEX_EXPRESSION and (token := self._accept({TokenDelimiter.LPAREN})):
                arguments = []
                if (current := self._current_token()) and current.type != TokenDelimiter.RPAREN:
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
            if self._accept({TokenDelimiter.DOT}):
                member = self._match(MEMBER_NAMES)
                type_arguments: tuple[ASTNode, ...] = ()
                if (current := self._current_token()) and current.type == TokenDelimiter.LBRACKET:
                    if self._looks_like_valid_type_application():
                        type_arguments = self._parse_type_arguments()
                if self._accept({TokenDelimiter.LPAREN}):
                    arguments = []
                    if (current := self._current_token()) and current.type != TokenDelimiter.RPAREN:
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
        """Parses right-associated exponentiation."""
        node = self._postfix_expression()
        if token := self._accept({TokenOperator.POWER}):
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION, value=token.type, children=[node, self._unary()], token=token
            )
        return node

    def _term(self) -> ASTNode:
        """Parses multiplication, division, and remainder."""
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

    def _starts_type_test_operand(self) -> bool:
        """Report whether the operand after ``is`` is written as a type.

        Type keywords other than ``None`` start a type, as do ``Union[...]`` and
        junction types. A capitalized name applied to type arguments, such as
        ``Option[int32]`` or ``Box[string]``, is a type when the arguments parse
        as types. A bare name stays an expression; the analyzer reads it as a
        type when it resolves to one.
        """
        token = self._current_token()
        following = self._next_token()
        if token is None:
            return False
        if token.type in TYPE_ANNOTATIONS:
            return token.type != TokenAnnotationTypes.NONE
        if token.type == TokenKeyword.UNION:
            return True
        if token.type in {TokenKeyword.ANY, TokenKeyword.ALL, TokenIdentifier.IDENTIFIER}:
            if following is None or following.type != TokenDelimiter.LBRACKET:
                return False
            if token.type == TokenIdentifier.IDENTIFIER and not str(token.value)[:1].isupper():
                return False
            position = self.pos
            try:
                self._parse_type(allow_effects=False)  # type: ignore[attr-defined]
            except ParserError:
                return False
            finally:
                self.pos = position
            return True
        return False

    def _comparison_expression(self) -> ASTNode:
        """Parses comparison operators."""
        operands = [self._bitwise_or_expression()]
        operators: list[object] = []
        operator_tokens = []

        while True:
            token = self._current_token()
            if (
                token
                and token.type == TokenKeyword.IS
                and (next_token := self._next_token())
                and next_token.type == TokenKeyword.NOT
            ):
                self._advance()
                self._match({TokenKeyword.NOT})
                operator = "is not"
            elif (
                token
                and token.type == TokenKeyword.NOT
                and (next_token := self._next_token())
                and next_token.type == TokenKeyword.IN
            ):
                self._advance()
                self._match({TokenKeyword.IN})
                operator = "not in"
            elif token and token.type in COMPARISON_OPERATORS | {TokenKeyword.IN, TokenKeyword.IS}:
                self._advance()
                operator = token.type
            else:
                break
            if operator in {"is not", TokenKeyword.IS} and self._starts_type_test_operand():
                if operators:
                    raise ParserError(
                        "A type test cannot be chained", str(token.type), token.value, token.line, token.column
                    )
                test_type = self._parse_type(allow_effects=False)  # type: ignore[attr-defined]
                return ASTNode(
                    type=ASTType.TYPE_TEST,
                    value="is not" if operator == "is not" else "is",
                    children=operands,
                    token=token,
                    metadata={"test_type": test_type},
                )
            right = self._bitwise_or_expression()
            if operator in {TokenKeyword.IN, "not in"}:
                right = self._range_from(right, self._bitwise_or_expression)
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
        return self._range_from(self._logical_or_expression(), self._logical_or_expression)

    def _range_from(self, node: ASTNode, bound: Callable[[], ASTNode]) -> ASTNode:
        """Parse the rest of a range that starts with ``node``. After ``in``, a bound ends before ``and``."""
        while (token := self._current_token()) and token.type in {
            TokenOperator.RANGE,
            TokenOperator.RANGE_INCLUSIVE,
        }:
            self._advance()
            end = bound()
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

        Accepts four shapes:
        - IDENTIFIER followed by LPAREN -> function call form `f(a, b)`
        - NAME|self|super then DOT     -> qualified form `m.f` or `m.f(a, b)`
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
            and (next_token := self._next_token()) is not None
            and next_token.type == TokenDelimiter.LPAREN
        ):
            return self._factor()  # CALL_EXPRESSION path handles `f(...)`

        # `|> m.f` -> m.f(value), `|> m.f(a)` -> m.f(value, a). The analyzer
        # inserts the value into the last member of the chain.
        if (
            current.type in {TokenIdentifier.IDENTIFIER, TokenKeyword.SELF, TokenKeyword.SUPER}
            and (next_token := self._next_token()) is not None
            and next_token.type == TokenDelimiter.DOT
        ):
            start = self.pos
            stage = self._factor()
            if (following := self._current_token()) is None or following.type != TokenDelimiter.LBRACKET:
                return stage
            self.pos = start
            return self._bracketed_pipe_stage()
        if (
            current.type == TokenIdentifier.IDENTIFIER
            and (next_token := self._next_token()) is not None
            and next_token.type == TokenDelimiter.LBRACKET
        ):
            return self._bracketed_pipe_stage()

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

    def _bracketed_pipe_stage(self) -> ASTNode:
        """Parse a stage with type arguments: ``Box[int32].of`` or ``f[int32](a)``.

        A single type name, as in ``Box[Item].of``, still reads as an index.
        Any other receiver follows a call, as in ``a.f().g``, and is rejected.
        """
        token = self._current_token()
        stage = self._postfix_expression()
        metadata = stage.metadata
        if stage.type == ASTType.CLASS_MEMBER_ACCESS:
            receiver = metadata.get("junction_receiver_expression")
        elif stage.type == ASTType.CALL_EXPRESSION:
            receiver = metadata.get("junction_callable_receiver_expression")
        else:
            receiver = stage
        if receiver is None or (
            receiver is not stage
            and receiver.type == ASTType.INDEX_EXPRESSION
            and receiver.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
        ):
            return stage
        raise ParserError(
            "Brackets in a pipe stage hold the type arguments of a call or of a class, "
            "as in `f[int32]()` or `Box[int32].of`",
            token.type if token else None,
            token.value if token else None,
            token.line if token else None,
            token.column if token else None,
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

    def _await_expression(self) -> ASTNode:
        """Parse ``await expr``; its operand binds exactly like ``try``'s."""
        token = self._match({TokenKeyword.AWAIT})
        return ASTNode(type=ASTType.AWAIT_EXPRESSION, children=[self._expression()], token=token)

    def _has_expression_ahead(self) -> bool:
        """True if the next token can start an expression (not layout/closing)."""
        tok = self._current_token()
        if tok is None:
            return False
        if tok.type in {TokenIndentation.NEWLINE}:
            return False
        return tok.type not in {TokenDelimiter.RPAREN, TokenDelimiter.COMMA, TokenDelimiter.COLON}

    def _define_attribute_type(self) -> tuple[TokenAnnotationTypes, str | None, Token]:
        """Parse the type annotation that follows a ``:``.

        The lexer canonicalizes aliases (``int`` -> ``INT32``), so the token
        type itself is the canonical ``TokenAnnotationTypes`` member. Custom
        types (``: Person``) map to ``OBJECT`` and the declared name is
        returned alongside so the analyzer can resolve the class later.
        A missing annotation after ``:`` is a syntax error. The ``_``
        placeholder is rejected: ``let x: _ = 1`` is not a type annotation.

        Returns:
            ``(annotation, custom_name, token)`` — ``custom_name`` is the declared
            identifier for custom types, else ``None``.
        """
        current = self._current_token()
        # `...` equals a token type of annotations too, but only `tuple[T, ...]` can have it.
        if current and (
            type(current.type) is TokenLiteral and current.type in LITERALS_EQUAL_TO_TYPES | {TokenLiteral.ELLIPSIS}
        ):
            type_token = None
        else:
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
                "Self" if type_token.type == TokenKeyword.SELF_TYPE else self._qualified_type_name(type_token),  # type: ignore[attr-defined]
                type_token,
            )
        if isinstance(type_token.type, TokenAnnotationTypes):
            return type_token.type, None, type_token
        if type_token.type == TokenKeyword.UNION:
            raise ParserError(
                "'Union' needs its member types",
                type_token.type,
                type_token.value,
                type_token.line,
                type_token.column,
                help="Write the members in brackets: `Union[int32, string]`",
            )
        return TokenAnnotationTypes[type_token.value.upper()], None, type_token  # `None` is a literal token.


__all__ = ["CallableParserMixin", "ExpressionParserMixin"]
