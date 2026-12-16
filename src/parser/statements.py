"""Statement and declaration grammar for the parser.

``StatementParserMixin`` owns declarations, control-flow statements,
match patterns, function and class definitions, and the top-level
statement dispatch. It composes on top of ``ParserBase`` via multiple
inheritance; the public ``Parser`` wires this mixin together with
``ExpressionParserMixin`` and ``ParserBase``.
"""

from src.lexer import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser.constants import (
    COLLECTION_ANNOTATIONS,
    TYPE_DEFAULT_FACTORIES,
    TYPE_PARSE,
)
from src.parser.declarations import DeclarationStatementParserMixin
from src.parser.schema import (
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTType,
    ASTTypeValue,
    ParserError,
)
from src.lexer.scanners import is_custom_numeric_suffix


class StatementParserMixin(DeclarationStatementParserMixin):
    """Statement-level grammar: declarations, control flow, classes, and match."""

    def _assignment(self) -> ASTNode:
        """Parses variable declarations and assignments."""
        token_c = self._match({TokenKeyword.LET, TokenKeyword.CONST})
        is_const = token_c.type == TokenKeyword.CONST if token_c else False
        if self._starts_destructuring():  # type: ignore[attr-defined]
            return self._destructuring_declaration(is_const=is_const)  # type: ignore[attr-defined]
        identifier_token = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        attr_type = None
        type_name = None
        declared_type: ASTNode | None = None
        if (token := self._current_token()) and token.type == TokenDelimiter.COLON:
            self._match({TokenDelimiter.COLON})
            # Peek the next token to decide scalar/custom vs. generic parser.
            # A generic annotation always follows its base with ``[``.
            if (next_t := self._current_token()) and (
                next_t.type in COLLECTION_ANNOTATIONS
                or (
                    next_t.type
                    in {
                        TokenIdentifier.IDENTIFIER,
                        TokenKeyword.UNION,
                        TokenKeyword.ANY,
                        TokenKeyword.ALL,
                    }
                    and self._next_token() is not None
                    and self._next_token().type == TokenDelimiter.LBRACKET
                )
            ):
                declared_type = self._parse_type()
                attr_type = (
                    declared_type.value
                    if declared_type.value in COLLECTION_ANNOTATIONS
                    else TokenAnnotationTypes.OBJECT
                )
                type_name = declared_type.value if declared_type.value not in COLLECTION_ANNOTATIONS else None
            else:
                attr_type, type_name = self._define_attribute_type()

        token_assign = self._accept({TokenOperator.EQUAL})
        if token_assign:
            value: ASTNode = self._expression()
            if attr_type is None:
                attr_type = TYPE_PARSE.get(value.type, TokenAnnotationTypes.NONE)
                if value.type == ASTType.INTEGER_LITERAL and int(str(value.value).replace("_", ""), 0) >= 2**31:
                    # The analyzer infers the wider type, as it does for a signed literal.
                    attr_type = TokenAnnotationTypes.NONE
        elif attr_type == TokenAnnotationTypes.NONE:
            value = ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
        else:
            value = TYPE_DEFAULT_FACTORIES.get(attr_type, TYPE_DEFAULT_FACTORIES.get(TokenAnnotationTypes.NONE))()

        return ASTNode(
            ASTType.CONSTANT_DECLARATION if is_const else ASTType.VARIABLE_DECLARATION,
            value=ASTDeclaration(
                name=identifier_token.value,
                var_type=TokenAnnotationTypes.NONE if attr_type is None else attr_type,
                type_name=type_name,
                declared_type=declared_type,
            ),
            children=[value],
            token=identifier_token,
        )

    def _get_wrapped_block(self) -> list[ASTNode]:
        """Parse a block of statements wrapped in indentation.

        Recovers from individual malformed statements via
        ``_synchronize_to_depth``; the rest of the block keeps parsing. The
        block-level recovery keeps siblings inside the enclosing block
        instead of bubbling the error up and dropping the whole function;
        see tests/parser/test_parser_recovery.py.
        """
        body: list[ASTNode] = []

        # Blank/comment-only lines may precede the first indented statement.
        while self._current_token() is not None and self._current_token().type == TokenIndentation.NEWLINE:
            self._advance()
        # Consume leading INDENT but do not emit it.
        self._accept({TokenIndentation.INDENT})
        block_depth = self._indentation_depth()
        checked_pos = self.pos
        current_depth = block_depth

        def depth_after(token_index: int) -> int:
            """Indentation depth if we were to consume up to ``token_index``."""
            depth = 0
            for token in self.tokens[:token_index]:
                if token.type == TokenIndentation.INDENT:
                    depth += 1
                elif token.type == TokenIndentation.DEDENT:
                    depth = max(0, depth - 1)
            return depth

        while True:
            for consumed in self.tokens[checked_pos : self.pos]:
                if consumed.type == TokenIndentation.INDENT:
                    current_depth += 1
                elif consumed.type == TokenIndentation.DEDENT:
                    current_depth = max(0, current_depth - 1)
            checked_pos = self.pos
            if current_depth < block_depth:
                break
            token = self._current_token()
            if token is None or token.type == TokenIndentation.EOF:
                break
            # A DEDENT whose *post-consume* depth falls below our block
            # closes the block. Inner DEDENTs (closing nested blocks) keep
            # us parsing siblings.
            if token.type == TokenIndentation.DEDENT and depth_after(self.pos + 1) < block_depth:
                break
            # Layout tokens between statements are silently consumed.
            if token.type in {TokenIndentation.DEDENT, TokenIndentation.NEWLINE}:
                self._advance()
                continue
            try:
                stmt = self._statement()
            except ParserError as error:
                self._errors.append(error)
                self._synchronize_to_depth(block_depth)
                continue
            if stmt:
                body.append(stmt)

        # Consume trailing DEDENT/EOF but do not emit it.
        token = self._current_token()
        if token is not None and token.type in {TokenIndentation.DEDENT, TokenIndentation.EOF}:
            self._advance()
        return body

    def _get_wrapped_params(self, *, allow_self: bool = False) -> list[ASTTypeValue]:
        """Parses a comma-separated parameter list (name[: type][= default]).

        ``self`` is accepted only when the caller identifies an instance
        method. Callers check for an empty parameter list before calling.
        """
        params: list[ASTTypeValue] = []
        while True:
            accepted_names = {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER}
            if allow_self:
                accepted_names.add(TokenKeyword.SELF)
            param_name = self._match(accepted_names)
            attr_type = TokenAnnotationTypes.NONE
            type_name = None
            declared_type = None
            has_annotation = bool((token_m := self._current_token()) and token_m.type == TokenDelimiter.COLON)
            if has_annotation:
                self._match({TokenDelimiter.COLON})
                if self._looks_like_generic_type():
                    declared_type = self._parse_type()
                    if declared_type.value in COLLECTION_ANNOTATIONS:
                        attr_type = declared_type.value
                    else:
                        attr_type = TokenAnnotationTypes.OBJECT
                        type_name = str(declared_type.value)
                else:
                    attr_type, type_name = self._define_attribute_type()
            default = self._expression() if self._accept({TokenOperator.EQUAL}) else None

            params.append(
                ASTTypeValue(
                    name=param_name.value,
                    value=attr_type,
                    type_name=type_name,
                    declared_type=declared_type,
                    default=default,
                    has_annotation=has_annotation,
                )
            )

            if (token_t := self._current_token()) and token_t.type == TokenDelimiter.COMMA:
                self._match({TokenDelimiter.COMMA})
            else:
                break
        return params

    def _conditional_statement(self) -> ASTNode:
        """Parses if, match, loop, and for statements.

        When the block header parse fails (e.g. ``if true`` missing ``:``),
        the indented body of the malformed block is consumed via
        ``_synchronize_nested_block`` so siblings stay inside the enclosing
        function instead of leaking past the function body's dedent. The
        error is re-raised so the outer ``_get_wrapped_block`` records it.
        """
        token = self._current_token()
        if not token:
            raise ParserError("Unexpected end of input in conditional")

        if token.type == TokenKeyword.IF:
            outer_depth = self._indentation_depth()
            try:
                self._match({TokenKeyword.IF})
                condition = self._expression()
                self._match({TokenDelimiter.COLON})
                self._match({TokenIndentation.NEWLINE})
                body = self._get_wrapped_block()
            except ParserError:
                self._synchronize_nested_block(outer_depth)
                raise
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
            return self._match_statement()

        if token.type == TokenKeyword.LOOP:
            outer_depth = self._indentation_depth()
            try:
                self._match({TokenKeyword.LOOP})
                condition = None
                if self._current_token() and self._current_token().type != TokenDelimiter.COLON:
                    condition = self._expression()
                self._match({TokenDelimiter.COLON})
                self._match({TokenIndentation.NEWLINE})
                body = self._get_wrapped_block()
            except ParserError:
                self._synchronize_nested_block(outer_depth)
                raise
            return ASTNode(type=ASTType.LOOP_STATEMENT, value=condition, children=body, token=token)

        if token.type == TokenKeyword.FOR:
            outer_depth = self._indentation_depth()
            try:
                self._match({TokenKeyword.FOR})
                iterator = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                iterators = [ASTNode(type=ASTType.IDENTIFIER, value=iterator.value, token=iterator)]
                if self._accept({TokenDelimiter.COMMA}):
                    item = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                    iterators.append(ASTNode(type=ASTType.IDENTIFIER, value=item.value, token=item))
                self._match({TokenKeyword.IN})
                iterable = self._expression()
                self._match({TokenDelimiter.COLON})
                self._match({TokenIndentation.NEWLINE})
                body = self._get_wrapped_block()
            except ParserError:
                self._synchronize_nested_block(outer_depth)
                raise
            return ASTNode(
                type=ASTType.FOR_STATEMENT,
                value=iterators,
                children=iterators + [iterable] + body,
                token=token,
            )

        raise ParserError("Unexpected token in conditional", token.type, token.value, token.line, token.column)

    def _try_statement(self) -> ASTNode:
        """Parse a ``try:`` block with ``catch`` clauses and ``finally``."""
        outer_depth = self._indentation_depth()
        token = self._match({TokenKeyword.TRY})
        try:
            self._match({TokenDelimiter.COLON})
            self._match({TokenIndentation.NEWLINE})
            body = self._get_wrapped_block()
            clauses: list[ASTNode] = []
            while (current := self._current_token()) and current.type == TokenKeyword.CATCH:
                catch_token = self._advance()
                pattern = None
                if (current := self._current_token()) and current.type == TokenKeyword.AS:
                    self._advance()
                    identifier = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                    pattern = ASTNode(type=ASTType.IDENTIFIER, value=identifier.value, token=identifier)
                elif current and current.type != TokenDelimiter.COLON:
                    pattern = self._match_pattern()
                    if self._accept({TokenKeyword.AS}):
                        identifier = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                        pattern = ASTNode(
                            type=ASTType.BINDING_PATTERN,
                            value=identifier.value,
                            children=[pattern],
                            token=identifier,
                        )
                self._match({TokenDelimiter.COLON})
                self._match({TokenIndentation.NEWLINE})
                clauses.append(
                    ASTNode(
                        type=ASTType.CATCH_CLAUSE,
                        value=pattern,
                        children=self._get_wrapped_block(),
                        token=catch_token,
                    )
                )
            if (current := self._current_token()) and current.type == TokenKeyword.FINALLY:
                finally_token = self._advance()
                self._match({TokenDelimiter.COLON})
                self._match({TokenIndentation.NEWLINE})
                clauses.append(
                    ASTNode(
                        type=ASTType.FINALLY_CLAUSE,
                        children=self._get_wrapped_block(),
                        token=finally_token,
                    )
                )
            if not clauses:
                raise ParserError(
                    "try statement requires catch or finally", token.type, token.value, token.line, token.column
                )
            return ASTNode(type=ASTType.TRY_STATEMENT, value=body, children=clauses, token=token)
        except ParserError:
            if outer_depth > 0:
                self._synchronize_nested_block(outer_depth)
            raise

    def _match_pattern_atom(self) -> ASTNode:
        token = self._current_token()
        if token is None:
            raise ParserError("Match pattern expected before end of input", None, None, None, None)

        if token.type == TokenIdentifier.PLACEHOLDER:
            self._advance()
            return ASTNode(type=ASTType.WILDCARD_PATTERN, token=token)

        if token.type == TokenDelimiter.LBRACKET:
            return self._list_match_pattern()  # type: ignore[attr-defined]

        if token.type == TokenDelimiter.LPAREN:
            return self._tuple_match_pattern()  # type: ignore[attr-defined]

        if token.type in {TokenIdentifier.IDENTIFIER, TokenKeyword.SELF}:
            self._advance()
            if token.value in {"Ok", "Err"} and self._accept({TokenDelimiter.LPAREN}):
                payload = self._match_pattern()
                self._match({TokenDelimiter.RPAREN})
                return ASTNode(type=ASTType.RESULT_PATTERN, value=token.value, children=[payload], token=token)
            if self._accept({TokenDelimiter.LBRACE}):
                fields: list[ASTNode] = []
                while (field := self._current_token()) and field.type != TokenDelimiter.RBRACE:
                    if field.type == TokenLiteral.ELLIPSIS:
                        fields.append(self._record_rest_pattern())  # type: ignore[attr-defined]
                        self._accept({TokenDelimiter.COMMA})
                        break
                    name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                    if self._accept({TokenDelimiter.COLON}):
                        value = self._match_pattern()
                    else:
                        value = ASTNode(type=ASTType.IDENTIFIER_PATTERN, value=name.value, token=name)
                    fields.append(ASTNode(type=ASTType.MAP_ENTRY, value=name.value, children=[value], token=name))
                    if not self._accept({TokenDelimiter.COMMA}):
                        break
                self._match({TokenDelimiter.RBRACE})
                return ASTNode(type=ASTType.STRUCT_PATTERN, value=token.value, children=fields, token=token)
            return ASTNode(type=ASTType.IDENTIFIER_PATTERN, value=token.value, token=token)

        return self._unary()

    def _match_pattern(self) -> ASTNode:
        left = self._match_pattern_atom()
        operator = None
        if (operator := self._current_token()) and operator.type in {
            TokenOperator.RANGE,
            TokenOperator.RANGE_INCLUSIVE,
        }:
            self._advance()
            right = self._match_pattern_atom()
            left = ASTNode(type=ASTType.RANGE_PATTERN, value=operator.type, children=[left, right], token=operator)

        alternatives = [left]
        while self._accept({TokenKeyword.OR}):
            alternatives.append(self._match_pattern_atom())
            if (op2 := self._current_token()) and op2.type in {
                TokenOperator.RANGE,
                TokenOperator.RANGE_INCLUSIVE,
            }:
                self._advance()
                right_atom = self._match_pattern_atom()
                alternatives[-1] = ASTNode(
                    type=ASTType.RANGE_PATTERN,
                    value=op2.type,
                    children=[alternatives[-1], right_atom],
                    token=op2,
                )
        if len(alternatives) > 1:
            left = ASTNode(type=ASTType.OR_PATTERN, children=alternatives, token=operator or left.token)

        if self._accept({TokenKeyword.AS}):
            binding = self._match({TokenIdentifier.IDENTIFIER})
            return ASTNode(type=ASTType.BINDING_PATTERN, value=binding.value, children=[left], token=binding)
        return left

    def _match_pattern_has_wildcard(self, pattern: ASTNode) -> bool:
        if pattern.type == ASTType.WILDCARD_PATTERN:
            return True
        if pattern.type == ASTType.LIST_PATTERN:
            return False
        if pattern.type == ASTType.TUPLE_PATTERN and any(
            child.type == ASTType.REST_PATTERN for child in pattern.children
        ):
            return False
        return any(isinstance(child, ASTNode) and self._match_pattern_has_wildcard(child) for child in pattern.children)

    def _parse_match(self, expression: bool) -> ASTNode:
        outer_depth = self._indentation_depth()
        token = self._match({TokenKeyword.MATCH})
        subject = self._expression()
        self._match({TokenDelimiter.COLON})
        self._match({TokenIndentation.NEWLINE})
        self._match({TokenIndentation.INDENT})
        arms: list[ASTNode] = []
        try:
            while (current := self._current_token()) and current.type not in {
                TokenIndentation.DEDENT,
                TokenIndentation.EOF,
            }:
                if current.type == TokenIndentation.NEWLINE:
                    self._advance()
                    continue
                pattern = self._match_pattern()
                guard = None
                if self._accept({TokenKeyword.IF}):
                    guard = self._expression()
                self._match({TokenOperator.DOUBLE_ARROW})
                result = self._expression()
                children = [pattern, result] if guard is None else [pattern, guard, result]
                arms.append(ASTNode(type=ASTType.MATCH_ARM, children=children, token=current))
                self._accept({TokenIndentation.NEWLINE})

            self._match({TokenIndentation.DEDENT})
            if not arms:
                raise ParserError(
                    "Match block requires at least one arm", token.type, token.value, token.line, token.column
                )
            final_arm = arms[-1]
            final_pattern = final_arm.children[0]
            rest_pattern = final_pattern
            while rest_pattern.type == ASTType.BINDING_PATTERN:
                rest_pattern = rest_pattern.children[0]
            tuple_pattern = rest_pattern.type == ASTType.TUPLE_PATTERN
            list_rest = (
                rest_pattern.type == ASTType.LIST_PATTERN
                and len(rest_pattern.children) == 1
                and rest_pattern.children[0].type == ASTType.REST_PATTERN
            )
            if final_pattern.type != ASTType.WILDCARD_PATTERN and not tuple_pattern and not list_rest:
                raise ParserError(
                    "Match block must end with a bare '_' wildcard arm",
                    token.type,
                    token.value,
                    token.line,
                    token.column,
                )
            if len(final_arm.children) == 3:
                raise ParserError(
                    "Match wildcard '_' must be unguarded to act as the catch-all arm",
                    token.type,
                    token.value,
                    token.line,
                    token.column,
                )
            for arm in arms[:-1]:
                if self._match_pattern_has_wildcard(arm.children[0]):
                    raise ParserError(
                        "Match wildcard '_' is only valid as the final arm",
                        token.type,
                        token.value,
                        token.line,
                        token.column,
                    )
        except ParserError:
            if outer_depth > 0:
                self._synchronize_nested_block(outer_depth)
            raise
        node_type = ASTType.MATCH_EXPRESSION if expression else ASTType.MATCH_STATEMENT
        return ASTNode(type=node_type, value=subject, children=arms, token=token)

    def _match_statement(self) -> ASTNode:
        """Parse an indented match statement with expression arms."""
        return self._parse_match(expression=False)

    def _match_expression(self) -> ASTNode:
        """Parse a match expression in an expression position."""
        return self._parse_match(expression=True)

    def _function_statement(self, *, allow_self: bool = False) -> ASTNode:
        """Parse a function or method declaration."""
        token_f = self._match({TokenKeyword.FN, TokenKeyword.FUNCTION})

        # Bypass main function here to avoid conflict
        is_main = getattr(self._current_token(), "type", None) == TokenKeyword.MAIN
        if is_main:
            self._match({TokenKeyword.MAIN})
        else:
            # Regular function parsing
            func_name_token = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        type_parameters = ()
        type_parameter_bounds = ()
        if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
            type_parameters, type_parameter_bounds = self._parse_type_parameters()

        self._match({TokenDelimiter.LPAREN})

        params = []
        if (token := self._current_token()) and token.type != TokenDelimiter.RPAREN:
            params = self._get_wrapped_params(allow_self=allow_self)

        self._match({TokenDelimiter.RPAREN})

        attr_type = TokenAnnotationTypes.NONE
        return_type_name = None
        return_type_node = None
        if (token_an := self._current_token()) and token_an.type == TokenOperator.ARROW:
            self._match({TokenOperator.ARROW})
            if token_an := self._current_token():
                grouped_return = bool(self._accept({TokenDelimiter.LPAREN}))
                if grouped_return:
                    return_type_node = self._parse_type()
                    self._match({TokenDelimiter.RPAREN})
                    attr_type = TokenAnnotationTypes.OBJECT
                    return_type_name = str(return_type_node.value)
                else:
                    token_an = self._current_token()
                is_named_generic = (
                    token_an.type == TokenIdentifier.IDENTIFIER
                    and self._next_token() is not None
                    and self._next_token().type == TokenDelimiter.LBRACKET
                )
                is_junction_type = token_an.type in {TokenKeyword.ANY, TokenKeyword.ALL}
                if not grouped_return and (
                    token_an.type in COLLECTION_ANNOTATIONS or is_named_generic or is_junction_type
                ):
                    return_type_node = self._parse_type(allow_effects=False)
                    if return_type_node.value in COLLECTION_ANNOTATIONS:
                        attr_type = return_type_node.value
                    elif return_type_node.type == ASTType.JUNCTION_TYPE:
                        attr_type = TokenAnnotationTypes.OBJECT
                    else:
                        attr_type = TokenAnnotationTypes.OBJECT
                        return_type_name = str(return_type_node.value)
                elif not grouped_return:
                    attr_type, return_type_name = self._define_attribute_type()

        effects = self._effect_clause()
        self._match({TokenDelimiter.COLON})
        token_m = self._match({TokenIndentation.NEWLINE})
        # Consume leading NEWLINE but do not emit it.
        _ = token_m
        body = self._get_wrapped_block()

        return ASTNode(
            type=ASTType.MAIN_DECLARATION if is_main else ASTType.FUNCTION_DECLARATION,
            value=ASTFunctionDeclaration(
                name="main" if is_main else func_name_token.value,
                params=params,
                return_type=attr_type,
                return_type_name=return_type_name,
                return_type_node=return_type_node,
                type_parameters=type_parameters,
                type_parameter_bounds=type_parameter_bounds,
                effects=effects,
            ),
            children=body,
            token=token_f,
        )

    def _return_statement(self) -> ASTNode:
        """Parses return statements; the expression is optional."""
        token = self._match({TokenKeyword.RETURN})
        expr: ASTNode | None = None
        if self._has_expression_ahead():
            expr = self._expression()
            if expr.type == ASTType.ABORT_EXPRESSION:
                return expr  # `abort` is already terminal, so `return` adds nothing.
        return ASTNode(
            type=ASTType.RETURN_STATEMENT,
            value=TokenKeyword.RETURN,
            children=[expr] if expr is not None else [],
            token=token,
        )

    def _break_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.BREAK})
        return ASTNode(type=ASTType.BREAK_STATEMENT, token=token)

    def _continue_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.CONTINUE})
        return ASTNode(type=ASTType.CONTINUE_STATEMENT, token=token)

    def _assert_statement(self) -> ASTNode:
        """Parse `assert <expression>`; the expression must be bool."""
        token = self._match({TokenKeyword.ASSERT})
        if not self._has_expression_ahead():
            raise ParserError("assert requires a condition", token.type, token.value, token)
        condition = self._expression()
        return ASTNode(
            type=ASTType.ASSERT_STATEMENT,
            value=TokenKeyword.ASSERT,
            children=[condition],
            token=token,
        )

    def _import_statement(self) -> ASTNode:
        """Parse `import module` and `from module import name as alias`.

        The AST keeps the module in ``value`` and imported names in children;
        aliases are represented as ``(name, alias)`` child values.
        """
        token = self._match({TokenKeyword.IMPORT, TokenKeyword.FROM})
        if token.type == TokenKeyword.IMPORT:
            module = self._match({TokenIdentifier.IDENTIFIER})
            parts = [module.value]
            while self._accept({TokenDelimiter.DOT}):
                parts.append(self._match({TokenIdentifier.IDENTIFIER}).value)
            alias = self._match({TokenIdentifier.IDENTIFIER}).value if self._accept({TokenKeyword.AS}) else None
            return ASTNode(
                type=ASTType.IMPORT_STATEMENT,
                value=".".join(parts),
                token=token,
                metadata={"alias": alias} if alias is not None else {},
            )

        module = self._match({TokenIdentifier.IDENTIFIER})
        module_parts = [module.value]
        while self._accept({TokenDelimiter.DOT}):
            module_parts.append(self._match({TokenIdentifier.IDENTIFIER}).value)
        self._match({TokenKeyword.IMPORT})
        names = []
        while True:
            name = self._match({TokenIdentifier.IDENTIFIER})
            alias = name.value
            if self._accept({TokenKeyword.AS}):
                alias = self._match({TokenIdentifier.IDENTIFIER}).value
            names.append(ASTNode(type=ASTType.IDENTIFIER, value=(name.value, alias), token=name))
            if not self._accept({TokenDelimiter.COMMA}):
                break
        return ASTNode(type=ASTType.IMPORT_STATEMENT, value=".".join(module_parts), children=names, token=token)

    def _module_declaration(self) -> ASTNode:
        token = self._match({TokenKeyword.MODULE})
        module = self._match({TokenIdentifier.IDENTIFIER})
        parts = [module.value]
        while self._accept({TokenDelimiter.DOT}):
            parts.append(self._match({TokenIdentifier.IDENTIFIER}).value)
        return ASTNode(type=ASTType.MODULE_DECLARATION, value=".".join(parts), token=token)

    def _literal_declaration(self) -> ASTNode:
        token = self._match({TokenKeyword.LITERAL})
        suffix = self._match({TokenIdentifier.IDENTIFIER})
        if not is_custom_numeric_suffix(suffix.value):
            raise ParserError(
                "Numeric literal suffix must use identifier characters",
                suffix.type,
                suffix.value,
                suffix.line,
                suffix.column,
            )
        self._match({TokenDelimiter.COLON})
        declared_type = self._parse_type()  # type: ignore[attr-defined]
        self._match({TokenOperator.EQUAL})
        expression = self._expression()  # type: ignore[attr-defined]
        return ASTNode(
            type=ASTType.LITERAL_DECLARATION,
            value=suffix.value,
            children=[declared_type, expression],
            token=token,
            metadata={"suffix_token": suffix},
        )

    def _export_declaration(self) -> ASTNode:
        token = self._match({TokenKeyword.EXPORT})
        if self._current_token() and self._current_token().type == TokenIdentifier.IDENTIFIER:
            names = []
            while True:
                name = self._match({TokenIdentifier.IDENTIFIER})
                names.append(ASTNode(type=ASTType.IDENTIFIER, value=name.value, token=name))
                if not self._accept({TokenDelimiter.COMMA}):
                    break
            return ASTNode(type=ASTType.EXPORT_DECLARATION, value="names", children=names, token=token)

        declaration = self._statement()
        exportable = {
            ASTType.FUNCTION_DECLARATION,
            ASTType.CLASS_DECLARATION,
            ASTType.RECORD_DECLARATION,
            ASTType.PROTOCOL_DECLARATION,
            ASTType.VARIABLE_DECLARATION,
            ASTType.DESTRUCTURING_DECLARATION,
            ASTType.CONSTANT_DECLARATION,
            ASTType.LITERAL_DECLARATION,
        }
        if declaration is None or declaration.type not in exportable:
            raise ParserError(
                "export must wrap a declaration or list of names", token.type, token.value, token.line, token.column
            )
        return ASTNode(type=ASTType.EXPORT_DECLARATION, value="declaration", children=[declaration], token=token)

    def _decorated_statement(self) -> ASTNode:
        token = self._match({TokenOperator.AT})
        decorator = self._expression()
        self._match({TokenIndentation.NEWLINE})
        declaration = self._statement()
        if declaration is None:
            raise ParserError("Decorator must precede a declaration", token.type, token.value, token.line, token.column)
        return ASTNode(
            type=ASTType.DECORATOR,
            value=decorator.value,
            children=[declaration],
            token=token,
        )

    def _statement(self) -> ASTNode | None:
        """General statement parser."""
        token = self._current_token()
        if not token:
            return None

        if token.type in {TokenKeyword.LET, TokenKeyword.CONST}:
            return self._assignment()
        if token.type == TokenKeyword.LITERAL:
            return self._literal_declaration()
        if token.type == TokenKeyword.EFFECT:
            return self._effect_declaration()
        if token.type == TokenKeyword.HANDLE:
            return self._handler_expression()
        if (
            token.type == TokenKeyword.TRY
            and self._next_token() is not None
            and self._next_token().type == TokenDelimiter.COLON
        ):
            return self._try_statement()
        if token.type in {TokenKeyword.FN, TokenKeyword.FUNCTION}:
            return self._function_statement()
        if token.type in {TokenKeyword.IF, TokenKeyword.MATCH, TokenKeyword.LOOP, TokenKeyword.FOR}:
            return self._conditional_statement()
        if token.type == TokenKeyword.RETURN:
            return self._return_statement()
        if token.type == TokenKeyword.BREAK:
            return self._break_statement()
        if token.type == TokenKeyword.CONTINUE:
            return self._continue_statement()
        if token.type == TokenKeyword.ASSERT:
            return self._assert_statement()
        if token.type == TokenKeyword.MODULE:
            return self._module_declaration()
        if token.type == TokenKeyword.EXPORT:
            return self._export_declaration()
        if token.type in {TokenKeyword.IMPORT, TokenKeyword.FROM}:
            return self._import_statement()
        if token.type == TokenOperator.AT:
            return self._decorated_statement()
        if token.type in {TokenKeyword.CLASS, TokenKeyword.ABSTRACT}:
            return self._class_statement()
        if token.type == TokenKeyword.PROTOCOL:
            return self._protocol_statement()
        if token.type == TokenKeyword.RECORD:
            return self._record_statement()

        # Consume layout tokens silently before falling back to expression.
        if token.type in {
            TokenIndentation.NEWLINE,
            TokenIndentation.INDENT,
            TokenIndentation.DEDENT,
            TokenIndentation.EOF,
        }:
            self._advance()
            return None

        return self._try_destructuring_assignment() or self._expression()  # type: ignore[attr-defined]


__all__ = ["StatementParserMixin"]
