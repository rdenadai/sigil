"""Recursive-descent parser for the Sigil programming language.

Consumes the flat token stream produced by the lexer and builds an AST of
``ASTNode`` objects. Precedence is handled by layered expression methods
(factor -> unary -> term -> additive -> comparison -> and -> or -> ternary
-> assignment, with pipe applied at the top of ``_expression``).
"""

from collections.abc import Iterable
from typing import Any

from src.lexer import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
)
from src.parser.schema import (
    ASTClassAttribute,
    ASTClassMethod,
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTType,
    ASTTypeValue,
    ParserError,
)


class Parser:
    """Parses a token list into an AST of ``ASTNode`` objects.

    Uses recursive descent with a cursor-based token stream. Layout tokens
    (NEWLINE/INDENT/DEDENT) are preserved as AST nodes so that downstream
    consumers can reconstruct source formatting.
    """

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0
        self._ast: dict[str, Any] = {"type": ASTType.PROGRAM, "body": []}

        # Cache commonly used token type sets for performance
        self._ast_type_annotations = {kw.name for kw in TokenAnnotationTypes}
        self._comparison_operators = {
            TokenOperator.EQUAL_EQUAL,
            TokenOperator.NOT_EQUAL,
            TokenOperator.LESS,
            TokenOperator.LESS_EQUAL,
            TokenOperator.GREATER,
            TokenOperator.GREATER_EQUAL,
        }
        self._term_operators = {
            TokenOperator.MULTIPLY,
            TokenOperator.DIVIDE,
            TokenOperator.FLOOR_DIV,
            TokenOperator.POWER,
            TokenOperator.MOD,
        }
        self._token_indentation_types = {TokenIndentation.NEWLINE}
        self.types_select = {
            TokenAnnotationTypes.BOOL: ASTNode(type=ASTType.BOOLEAN_LITERAL, value="false", token=None),
            TokenAnnotationTypes.BYTE: ASTNode(type=ASTType.BYTE_LITERAL, value="0b0", token=None),
            TokenAnnotationTypes.INT8: ASTNode(type=ASTType.INTEGER_LITERAL, value="0", token=None),
            TokenAnnotationTypes.INT32: ASTNode(type=ASTType.INTEGER_LITERAL, value="0", token=None),
            TokenAnnotationTypes.INT64: ASTNode(type=ASTType.INTEGER_LITERAL, value="0", token=None),
            TokenAnnotationTypes.FLOAT32: ASTNode(type=ASTType.FLOAT_LITERAL, value="0.0", token=None),
            TokenAnnotationTypes.FLOAT64: ASTNode(type=ASTType.FLOAT_LITERAL, value="0.0", token=None),
            TokenAnnotationTypes.COMPLEX: ASTNode(type=ASTType.COMPLEX_LITERAL, value="0j", token=None),
            TokenAnnotationTypes.STRING: ASTNode(type=ASTType.STRING_LITERAL, value="", token=None),
            TokenAnnotationTypes.NONE: ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None),
            TokenAnnotationTypes.ELLIPSIS: ASTNode(type=ASTType.ELLIPSIS_LITERAL, value="...", token=None),
            TokenAnnotationTypes.OBJECT: ASTNode(type=ASTType.OBJECT_LITERAL, value=None, token=None),
            TokenAnnotationTypes.CALLABLE: ASTNode(type=ASTType.CALLABLE_LITERAL, value=None, token=None),
        }
        self.type_parse = {
            ASTType.BOOLEAN_LITERAL: TokenAnnotationTypes.BOOL,
            ASTType.BYTE_LITERAL: TokenAnnotationTypes.BYTE,
            ASTType.INTEGER_LITERAL: TokenAnnotationTypes.INT32,
            ASTType.FLOAT_LITERAL: TokenAnnotationTypes.FLOAT32,
            ASTType.COMPLEX_LITERAL: TokenAnnotationTypes.COMPLEX,
            ASTType.STRING_LITERAL: TokenAnnotationTypes.STRING,
            ASTType.NONE_LITERAL: TokenAnnotationTypes.NONE,
            ASTType.ELLIPSIS_LITERAL: TokenAnnotationTypes.ELLIPSIS,
            ASTType.OBJECT_LITERAL: TokenAnnotationTypes.OBJECT,
            ASTType.CALLABLE_LITERAL: TokenAnnotationTypes.CALLABLE,
        }

    @property
    def ast(self) -> dict[str, Any]:
        """The root AST node (Program) built by ``parse()``, available after parsing."""
        return self._ast

    def _current_token(self) -> Token | None:
        """Returns the token at the cursor, or None past the end."""
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def _previous_token(self) -> Token | None:
        """Returns the token before the cursor, or None at the start."""
        return self.tokens[self.pos - 1] if self.pos - 1 >= 0 else None

    def _next_token(self) -> Token | None:
        """Returns the token after the cursor, or None past the end."""
        return self.tokens[self.pos + 1] if self.pos + 1 < len(self.tokens) else None

    def _advance(self):
        """Moves the cursor forward by one token."""
        self.pos += 1

    def _rewind(self):
        """Moves the cursor back by one token (clamped to zero)."""
        self.pos -= 1
        self.pos = max(self.pos, 0)

    def _match(self, expected_types: set[str]) -> Token:
        """Consume token if it matches expected_type, else raise SyntaxError."""
        token = self._current_token()
        if token and token.type in expected_types:
            self._advance()
            return token
        raise ParserError(
            f"Expected one of {expected_types} but got {token.type if token else 'EOF'}",
            token.type if token else None,
            token.value if token else None,
            token.line if token else None,
            token.column if token else None,
        )

    def _accept(self, expected_types: Iterable[Any]) -> Token | None:
        """Consumes and returns the current token if its type matches, else None."""
        token = self._current_token()
        if token and token.type in expected_types:
            self._advance()
            return token
        return None

    def _factor(self) -> ASTNode:
        """Parses the highest-precedence expressions (factors)."""
        token = self._current_token()
        if not token:
            raise ParserError("Unexpected end of input in expression")

        if token.type in {TokenLiteral.INTEGER}:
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

        # Function call
        if (
            (token_m := self._current_token())
            and token_m.type in {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER, TokenAnnotationTypes.COMPLEX}
            and self._next_token()
            and getattr(self._next_token(), "type", None) == TokenDelimiter.LPAREN
        ):
            identifier_token = self._match(
                {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER, TokenAnnotationTypes.COMPLEX}
            )
            self._match({TokenDelimiter.LPAREN})
            args = []
            if (token_i := self._current_token()) and token_i.type != TokenDelimiter.RPAREN:
                args.append(self._expression())
                while (token_k := self._current_token()) and token_k.type == TokenDelimiter.COMMA:
                    self._match({TokenDelimiter.COMMA})
                    args.append(self._expression())
            self._match({TokenDelimiter.RPAREN})
            return ASTNode(
                type=ASTType.CALL_EXPRESSION,
                value=identifier_token.value,
                children=args,
                token=identifier_token,
            )

        # Parenthesized expression
        if token.type == TokenDelimiter.LPAREN:
            self._advance()
            node = self._expression()
            self._match({TokenDelimiter.RPAREN})
            return node

        # Identifier / member access
        if token.type in {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER, TokenKeyword.SELF}:
            self._advance()
            node = ASTNode(type=ASTType.IDENTIFIER, value=token.value, token=token)
            # Chain member access (a.b.c)
            nodes = []
            while _ := self._accept({TokenDelimiter.DOT}):
                member = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                if (token_n := self._current_token()) and token_n.type == TokenDelimiter.LPAREN:
                    # Function call on member
                    self._match({TokenDelimiter.LPAREN})
                    args = []
                    if (token_i := self._current_token()) and token_i.type != TokenDelimiter.RPAREN:
                        args.append(self._expression())
                        while (token_k := self._current_token()) and token_k.type == TokenDelimiter.COMMA:
                            self._match({TokenDelimiter.COMMA})
                            args.append(self._expression())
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

        # Lambda expression
        if token.type in {TokenKeyword.LAMBDA, TokenKeywordSpecial.LAMBDA_SPECIAL}:
            self._match({TokenKeyword.LAMBDA, TokenKeywordSpecial.LAMBDA_SPECIAL})
            params = self._get_wrapped_params()
            return_type_token = TokenAnnotationTypes.NONE
            if self._accept({TokenOperator.ARROW}):
                rt = self._match(self._ast_type_annotations)
                if isinstance(rt.type, TokenAnnotationTypes):
                    return_type_token = rt.type
                else:
                    return_type_token = TokenAnnotationTypes[rt.value.upper()]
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
                elif token_s.type in {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER, TokenKeyword.SELF}:
                    segments.append(self._expression())
                elif token_s.type == TokenLiteral.STRING_TEMPLATE:
                    # Handle raw string templates without interpolation
                    self._advance()
            # Consume closing backtick
            self._accept({TokenDelimiter.BACKSTICK})
            return ASTNode(type=ASTType.STRING_TEMPLATE, children=segments, token=token)

        raise ParserError("Unexpected token in expression", token.type, token.value, token.line, token.column)

    def _unary(self) -> ASTNode:
        """Parses unary operators."""
        if (token := self._current_token()) and token.type in {
            TokenKeyword.NOT,
            TokenOperator.MINUS,
        }:
            self._advance()
            right = self._unary()
            return ASTNode(
                type=ASTType.UNARY_EXPRESSION,
                value=TokenKeyword.NOT if token.type == TokenKeyword.NOT else token.value,
                children=[right],
                token=token,
            )
        return self._factor()

    def _term(self) -> ASTNode:
        """Parses multiplication, division, and other higher-precedence operators."""
        node = self._unary()

        while (token := self._current_token()) and token.type in self._term_operators:
            self._advance()
            right = self._unary()
            node = ASTNode(
                type=ASTType.BINARY_EXPRESSION,
                value=token.value,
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
                value=token.value,
                children=[node, right],
                token=token,
            )

        return node

    def _comparison_expression(self) -> ASTNode:
        """Parses comparison operators."""
        node = self._additive_expression()

        while (token := self._current_token()) and token.type in self._comparison_operators:
            self._advance()
            right = self._additive_expression()
            node = ASTNode(
                type=ASTType.LOGICAL_EXPRESSION,
                value=token.type,
                children=[node, right],
                token=token,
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
        """Parse ternary expressions: condition ? true_expr : false_expr."""
        node = self._logical_or_expression()

        if ternary_token := self._accept({TokenOperator.QUESTION}):
            body = [node]
            body.extend(self._get_blocks())
            true_expr = self._expression()
            body.append(true_expr)
            body.extend(self._get_blocks())
            self._match({TokenDelimiter.COLON})
            body.extend(self._get_blocks())
            false_expr = self._expression()
            body.append(false_expr)
            node = ASTNode(type=ASTType.TERNARY_EXPRESSION, token=ternary_token)
            body.extend(self._get_blocks())
            node.children = body
            return node

        return node

    def _pipe_expression(self) -> ASTNode:
        """Parse pipe expressions: expr |> func |> func."""
        node = self._logical_or_expression()

        while token_s := self._accept({TokenOperator.PIPE}):
            # Can pipe to identifier or function call
            if (token_m := self._next_token()) and token_m.type == TokenDelimiter.LPAREN:
                # Function call
                func_call = self._expression()  # This will parse the function call
                node = ASTNode(type=ASTType.PIPE_EXPRESSION, children=[node, func_call], token=token_s)
            else:
                # Simple identifier
                func_name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                func_node = ASTNode(type=ASTType.IDENTIFIER, value=func_name.value, token=func_name)
                node = ASTNode(type=ASTType.PIPE_EXPRESSION, children=[node, func_node], token=token_s)

        return node

    def _expression(self) -> ASTNode:
        """Parses a full expression, including assignment and pipe chains."""

        # Try ternary first (lowest precedence)
        node = self._assignment_expression()

        # Then try pipe expressions
        if (token := self._current_token()) and token.type == TokenOperator.PIPE:
            return self._pipe_expression()

        return node

    def _assignment_expression(self) -> ASTNode:
        """Parse assignment expressions."""
        node = self._ternary_expression()

        if token := self._accept({TokenOperator.EQUAL}):
            value = self._ternary_expression()
            if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                raise ParserError("Invalid assignment target", node.type, node.value)
            return ASTNode(type=ASTType.ASSIGNMENT_EXPRESSION, children=[node, value], token=token)

        return node

    def _assignment(self) -> ASTNode:
        """Parses variable declarations and assignments."""
        token_c = self._match({TokenKeyword.LET, TokenKeyword.CONST})
        is_const = token_c.type == TokenKeyword.CONST if token_c else False
        identifier_token = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        attr_type = None
        if (token := self._current_token()) and token.type == TokenDelimiter.COLON:
            self._match({TokenDelimiter.COLON})
            attr_type = self._define_attribute_type()

        token_assign = self._accept({TokenOperator.EQUAL})
        if token_assign:
            value: ASTNode = self._expression()
            if attr_type is None:
                attr_type = self.type_parse.get(value.type, TokenAnnotationTypes.NONE)
        elif attr_type == TokenAnnotationTypes.NONE:
            value = ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
        else:
            value = self.types_select.get(attr_type, ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None))

        return ASTNode(
            ASTType.CONSTANT_DECLARATION if is_const else ASTType.VARIABLE_DECLARATION,
            value=ASTDeclaration(
                name=identifier_token.value,
                var_type=TokenAnnotationTypes.NONE if attr_type is None else attr_type,
            ),
            children=[value],
            token=identifier_token,
        )

    def _get_blocks(self) -> list[ASTNode]:
        """Parses multiple blocks of statements wrapped in indentation."""
        body: list[ASTNode] = []
        while (token := self._current_token()) and token.type in {
            TokenIndentation.NEWLINE,
            TokenIndentation.INDENT,
            TokenIndentation.DEDENT,
        }:
            if token.type == TokenIndentation.NEWLINE:
                body.append(ASTNode(type=ASTType.NEWLINE, token=token))
            elif token.type == TokenIndentation.DEDENT:
                body.append(ASTNode(type=ASTType.DEDENT, token=token))
            elif token.type == TokenIndentation.INDENT:
                body.append(ASTNode(type=ASTType.INDENT, token=token))
            elif token.type == TokenIndentation.EOF:
                body.append(ASTNode(type=ASTType.EOF, token=token))
            self._advance()
        return body

    def _get_wrapped_block(self) -> list[ASTNode]:
        """Parses a block of statements wrapped in indentation."""
        body: list[ASTNode] = []

        token = self._accept({TokenIndentation.INDENT})
        if token is not None:
            body.append(ASTNode(type=ASTType.INDENT, token=token))

        while (token := self._current_token()) and (token.type not in {TokenIndentation.DEDENT, TokenIndentation.EOF}):
            stmt = self._statement()
            if stmt:
                body.append(stmt)
        token = self._match({TokenIndentation.DEDENT, TokenIndentation.EOF})
        if token.type == TokenIndentation.DEDENT:
            body.append(ASTNode(type=ASTType.DEDENT, token=token))
        elif token.type == TokenIndentation.EOF:
            self._rewind()  # Keep EOF for outer parsing
        return body

    def _get_wrapped_params(self) -> list[ASTTypeValue]:
        """Parses a comma-separated parameter list (name[: type]).

        Assumes at least one parameter; callers check for an empty parameter
        list before calling.
        """
        params: list[ASTTypeValue] = []
        while True:
            param_name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
            attr_type = TokenAnnotationTypes.NONE
            if (token_m := self._current_token()) and token_m.type == TokenDelimiter.COLON:
                self._match({TokenDelimiter.COLON})
                attr_type = self._define_attribute_type()

            params.append(ASTTypeValue(name=param_name.value, value=attr_type))

            if (token_t := self._current_token()) and token_t.type == TokenDelimiter.COMMA:
                self._match({TokenDelimiter.COMMA})
            else:
                break
        return params

    def _conditional_statement(self) -> ASTNode:
        """Parses if, match, loop, and for statements."""
        token = self._current_token()
        if not token:
            raise ParserError("Unexpected end of input in conditional")

        if token.type == TokenKeyword.IF:
            self._match({TokenKeyword.IF})
            condition = self._expression()
            self._match({TokenDelimiter.COLON})
            self._match({TokenIndentation.NEWLINE})
            body = self._get_wrapped_block()
            if_node = ASTNode(type=ASTType.IF_STATEMENT, value=condition, children=body, token=token)

            nodes = [if_node]
            while (token_m := self._current_token()) and token_m.type == TokenKeyword.ELSE:
                self._advance()
                if (token_k := self._current_token()) and token_k.type == TokenKeyword.IF:
                    self._advance()
                    else_if_condition = self._expression()
                    self._match({TokenDelimiter.COLON})
                    self._match({TokenIndentation.NEWLINE})
                    body = self._get_wrapped_block()
                    else_if_node = ASTNode(
                        type=ASTType.ELSE_IF_STATEMENT, value=else_if_condition, children=body, token=token_k
                    )
                    nodes.append(else_if_node)
                else:
                    self._match({TokenDelimiter.COLON})
                    self._match({TokenIndentation.NEWLINE})
                    body = self._get_wrapped_block()
                    nodes.append(ASTNode(type=ASTType.ELSE_STATEMENT, children=body, token=token_m))
                    break
            return ASTNode(type=ASTType.CONDITIONAL_STATEMENT, children=nodes, token=token)

        if token.type == TokenKeyword.MATCH:
            # Match statement parsing not yet implemented
            raise ParserError(
                "Match statement parsing not yet implemented",
                token.type,
                token.value,
                token.line,
                token.column,
            )

        if token.type == TokenKeyword.LOOP:
            self._match({TokenKeyword.LOOP})
            self._match({TokenDelimiter.COLON})
            self._match({TokenIndentation.NEWLINE})
            body = self._get_wrapped_block()
            return ASTNode(type=ASTType.LOOP_STATEMENT, children=body, token=token)

        if token.type == TokenKeyword.FOR:
            self._match({TokenKeyword.FOR})
            iterator = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
            self._match({TokenKeyword.IN})
            iterable = self._expression()
            self._match({TokenDelimiter.COLON})
            self._match({TokenIndentation.NEWLINE})
            body = self._get_wrapped_block()
            return ASTNode(
                type=ASTType.FOR_STATEMENT,
                children=[ASTNode(type=ASTType.IDENTIFIER, value=iterator.value), iterable] + body,
                token=token,
            )

        raise ParserError("Unexpected token in conditional", token.type, token.value, token.line, token.column)

    def _function_statement(self) -> ASTNode:
        """Parses function declarations."""
        token_f = self._match({TokenKeyword.FN, TokenKeyword.FUNCTION})

        # Bypass main function here to avoid conflict
        is_main = getattr(self._current_token(), "type", None) == TokenKeyword.MAIN
        if is_main:
            self._match({TokenKeyword.MAIN})
        else:
            # Regular function parsing
            func_name_token = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        self._match({TokenDelimiter.LPAREN})

        params = []
        if (token := self._current_token()) and token.type != TokenDelimiter.RPAREN:
            params = self._get_wrapped_params()

        self._match({TokenDelimiter.RPAREN})

        attr_type = TokenAnnotationTypes.NONE
        if (token_an := self._current_token()) and token_an.type == TokenOperator.ARROW:
            self._match({TokenOperator.ARROW})
            attr_type = self._define_attribute_type()

        self._match({TokenDelimiter.COLON})
        token_m = self._match({TokenIndentation.NEWLINE})
        body: list[ASTNode] = [ASTNode(type=ASTType.NEWLINE, token=token_m)]
        body.extend(self._get_wrapped_block())

        return ASTNode(
            type=ASTType.MAIN_DECLARATION if is_main else ASTType.FUNCTION_DECLARATION,
            value=ASTFunctionDeclaration(
                name=TokenKeyword.MAIN if is_main else func_name_token.value,
                params=params,
                return_type=attr_type,
            ),
            children=body,
            token=token_f,
        )

    def _return_statement(self) -> ASTNode:
        """Parses return statements."""
        token = self._match({TokenKeyword.RETURN})
        expr = self._expression()
        return ASTNode(type=ASTType.RETURN_STATEMENT, value=TokenKeyword.RETURN, children=[expr], token=token)

    def _define_attribute_type(self) -> TokenAnnotationTypes:
        """Parse optional type annotation for variables and attributes.

        The lexer canonicalizes aliases (``int`` -> ``INT32``), so the token
        type itself is the canonical ``TokenAnnotationTypes`` member.
        """
        attr_type = TokenAnnotationTypes.NONE
        type_token = self._accept(
            {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER} | self._ast_type_annotations
        )
        if type_token:
            if type_token.type == TokenIdentifier.IDENTIFIER:
                attr_type = TokenAnnotationTypes.OBJECT  # Custom types default to OBJECT
            elif isinstance(type_token.type, TokenAnnotationTypes):
                attr_type = type_token.type
            else:
                attr_type = TokenAnnotationTypes[type_token.value.upper()]
        return attr_type

    def _class_attribute_definition(self, is_static: bool, is_pub: bool, is_const: bool) -> ASTNode:
        """Parse class attribute definitions with optional visibility and const modifiers."""
        identifier_token = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        attr_type = TokenAnnotationTypes.NONE
        if (token := self._current_token()) and token.type == TokenDelimiter.COLON:
            self._match({TokenDelimiter.COLON})
            attr_type = self._define_attribute_type()

        value = ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
        # Optional initialization
        if (token := self._current_token()) and token.type == TokenOperator.EQUAL:
            self._advance()
            value = self._expression()

        return ASTNode(
            ASTType.CLASS_ATTRIBUTE,
            value=ASTClassAttribute(
                name=identifier_token.value,
                attr_type=attr_type,
                is_static=is_static,
                is_pub=is_pub,
                is_const=is_const,
            ),
            children=[value],
            token=identifier_token,
        )

    def _class_statement(self) -> ASTNode:
        """Parse class declarations with inheritance and members."""
        token_c = self._match({TokenKeyword.CLASS})
        class_name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        # Handle inheritance: class Person(Human, Animal)
        inheritance = []
        if self._accept({TokenDelimiter.LPAREN}):
            inheritance.append(self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER}))
            while self._accept({TokenDelimiter.COMMA}):
                inheritance.append(self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER}))
            self._match({TokenDelimiter.RPAREN})

        self._match({TokenDelimiter.COLON})
        self._match({TokenIndentation.NEWLINE})

        # Parse class body
        token_i = self._match({TokenIndentation.INDENT})
        members = [ASTNode(type=ASTType.INDENT, token=token_i)]
        while (token := self._current_token()) and token.type != TokenIndentation.DEDENT:
            if token.type in self._token_indentation_types:
                # Handle newlines and indentation within class body
                if token.type == TokenIndentation.NEWLINE:
                    members.append(ASTNode(type=ASTType.NEWLINE, token=token))
                elif token.type == TokenIndentation.INDENT:
                    members.append(ASTNode(type=ASTType.INDENT, token=token))
                elif token.type == TokenIndentation.DEDENT:
                    members.append(ASTNode(type=ASTType.DEDENT, token=token))
                self._advance()
                continue

            # Parse attributes and methods with visibility modifiers
            is_static = True if self._accept({TokenKeyword.STATIC}) else False
            is_pub = True if self._accept({TokenKeyword.PUB}) else False
            is_const = True if self._accept({TokenKeyword.CONST}) else False

            if (token_n := self._current_token()) and token_n.type in {TokenKeyword.FN, TokenKeyword.FUNCTION}:
                # Method definition
                func = self._function_statement()
                method = ASTNode(
                    type=ASTType.CLASS_METHOD,
                    value=ASTClassMethod(
                        fn=func.value,
                        is_static=is_static,
                        is_pub=is_pub,
                    ),
                    children=func.children,
                    token=func.token,
                )
                members.append(method)
            else:
                # Attribute definition
                attr = self._class_attribute_definition(is_static, is_pub, is_const)
                members.append(attr)

        token_d = self._match({TokenIndentation.DEDENT})
        members.append(ASTNode(type=ASTType.DEDENT, token=token_d))
        return ASTNode(type=ASTType.CLASS_DECLARATION, value=class_name.value, children=members, token=token_c)

    def _statement(self) -> ASTNode | None:
        """General statement parser."""
        token = self._current_token()
        if not token:
            return None

        if token.type in {TokenKeyword.LET, TokenKeyword.CONST}:
            return self._assignment()
        if token.type == TokenKeyword.FUNCTION:
            return self._function_statement()
        if token.type in {TokenKeyword.IF, TokenKeyword.MATCH, TokenKeyword.LOOP, TokenKeyword.FOR}:
            return self._conditional_statement()
        if token.type == TokenKeyword.RETURN:
            return self._return_statement()
        if token.type == TokenKeyword.CLASS:
            return self._class_statement()
        if token.type == TokenIndentation.EOF:
            self._advance()
            return ASTNode(type=ASTType.EOF, token=token)
        if token.type == TokenIndentation.NEWLINE:
            self._advance()
            return ASTNode(type=ASTType.NEWLINE, token=token)
        if token.type == TokenIndentation.INDENT:
            self._advance()
            return ASTNode(type=ASTType.INDENT, token=token)
        if token.type == TokenIndentation.DEDENT:
            self._advance()
            return ASTNode(type=ASTType.DEDENT, token=token)

        return self._expression()

    def parse(self) -> dict[str, Any]:
        """Parses the token stream and returns the root Program AST node.

        Returns:
            A dict with ``type`` (ASTType.PROGRAM) and ``body`` (top-level nodes).
        """
        while self._current_token():
            if stmt := self._statement():
                self._ast["body"].append(stmt)
        return self._ast
