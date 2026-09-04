"""Semantic analyzer for the Sigil AST.

Walks the AST via ``NodeVisitor`` dispatch, checking declarations, assignments,
and binary expressions against the symbol table. Scope is tracked through
``SymbolTable`` chaining (each function/main body gets its own scope).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.analyzer.schema import SemanticError, Symbol, SymbolVar, TypeMismatchError
from src.lexer.token import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType

# Range bounds for integer type checking
INT8_LOWER_BOUND = -128
INT8_UPPER_BOUND = 127
INT32_LOWER_BOUND = -2147483648
INT32_UPPER_BOUND = 2147483647
INT64_LOWER_BOUND = -9223372036854775808
INT64_UPPER_BOUND = 9223372036854775807

# Range bounds for float type checking
FLOAT32_LOWER_BOUND = -3.4e38
FLOAT32_UPPER_BOUND = 3.4e38
FLOAT64_LOWER_BOUND = -1.7e308
FLOAT64_UPPER_BOUND = 1.7e308

# Maps literal AST node types to their annotation type
TYPE_PARSE: dict[str, str] = {
    ASTType.BOOLEAN_LITERAL: TokenAnnotationTypes.BOOL,
    ASTType.BYTE_LITERAL: TokenAnnotationTypes.BYTE,
    ASTType.INTEGER_LITERAL: TokenAnnotationTypes.INT32,
    ASTType.FLOAT_LITERAL: TokenAnnotationTypes.FLOAT32,
    ASTType.COMPLEX_LITERAL: TokenAnnotationTypes.COMPLEX,
    ASTType.STRING_LITERAL: TokenAnnotationTypes.STRING,
    ASTType.NONE_LITERAL: TokenAnnotationTypes.NONE,
    ASTType.ELLIPSIS_LITERAL: TokenAnnotationTypes.ELLIPSIS,
    ASTType.CALLABLE_LITERAL: TokenAnnotationTypes.CALLABLE,
    ASTType.OBJECT_LITERAL: TokenAnnotationTypes.OBJECT,
}

# Numeric annotation types that can be promoted to a wider type
NUMERIC_TYPES = {
    TokenAnnotationTypes.INT8,
    TokenAnnotationTypes.INT32,
    TokenAnnotationTypes.INT64,
    TokenAnnotationTypes.FLOAT32,
    TokenAnnotationTypes.FLOAT64,
    TokenAnnotationTypes.COMPLEX,
}

# Integer-family types (including complex, which holds an integer real part)
INT_TYPES = {
    TokenAnnotationTypes.INT8,
    TokenAnnotationTypes.INT32,
    TokenAnnotationTypes.INT64,
    TokenAnnotationTypes.COMPLEX,
}

# Float-family types (including complex, which holds a float real part)
FLOAT_TYPES = {
    TokenAnnotationTypes.FLOAT32,
    TokenAnnotationTypes.FLOAT64,
    TokenAnnotationTypes.COMPLEX,
}


class SymbolTable:
    """Lexical scope holding declared symbols, with chaining to outer scopes.

    Attributes:
        enclosing_scope: Parent ``SymbolTable``, or None for the global scope.
    """

    def __init__(self, enclosing_scope: SymbolTable | None = None):
        self._symbols: dict[str, Any] = {}
        self.enclosing_scope = enclosing_scope

    def define(self, name: str, value: Symbol) -> None:
        """Adds a symbol to this scope (overwrites any existing entry)."""
        self._symbols[name] = value

    def lookup(self, name: str) -> Any:
        """Returns the symbol for ``name``, searching enclosing scopes outward.

        Returns None if the name is not found in any scope.
        """
        symbol = self._symbols.get(name)
        if symbol is not None:
            return symbol
        # Check enclosing scopes
        if self.enclosing_scope is not None:
            return self.enclosing_scope.lookup(name)
        return None


class NodeVisitor:
    """Dispatches AST nodes to ``_visit_<TypeName>`` methods by node type.

    Layout nodes (NewLine, Indent, Dedent, EOF) are skipped silently.
    """

    def __init__(self) -> None:
        self._indentation_types = {ASTType.NEWLINE, ASTType.INDENT, ASTType.DEDENT, ASTType.EOF}

    def visit(self, node: ASTNode) -> Any:
        """Visits a node by dispatching to the matching ``_visit_*`` method.

        Falls back to ``generic_visit`` when no specific visitor exists.
        """
        if node.type in self._indentation_types:
            return None
        method_name = f"_visit_{node.type}"
        visitor: Callable[[ASTNode], Any] = getattr(self, method_name, self.generic_visit)
        return visitor(node)

    def generic_visit(self, node: ASTNode) -> None:
        """Raises ``SemanticError`` for AST node types with no visitor."""
        raise SemanticError(f"No _visit_{node.type} method", line=node.token.line, column=node.token.column)


class SemanticAnalyzer(NodeVisitor):
    """Performs scope tracking, type checking, and range validation on an AST.

    Checks performed:
        - Redeclaration in the same scope
        - Integer/float literal range vs. declared type
        - Type match between declared type and assigned value
        - Assignment target validity and const mutability
        - Binary expression operand type compatibility and numeric promotion

    Not yet visited (raise via ``generic_visit``): conditionals, loops,
    classes, returns, calls, lambdas, and templates.
    """

    def __init__(self, ast: dict[str, Any]):
        super().__init__()
        self._ast = ast
        self.current_scope = SymbolTable()
        self.scopes: list[SymbolTable] = []

    def _raise_error(
        self,
        message: str,
        node: ASTNode,
        error_class: SemanticError | TypeMismatchError = SemanticError,
    ) -> None:
        """Raises ``error_class`` with location taken from the node's token."""
        raise error_class(
            message,
            line=node.token.line if node.token else None,
            column=node.token.column if node.token else None,
        )

    def _visit_NoneLiteral(self, node: ASTNode) -> ASTNode:
        """Returns the None literal unchanged."""
        return node

    def _visit_EllipsisLiteral(self, node: ASTNode) -> ASTNode:
        """Returns the ellipsis literal unchanged."""
        return node

    def _visit_BooleanLiteral(self, node: ASTNode) -> ASTNode:
        """Returns the boolean literal unchanged."""
        return node

    def _visit_IntegerLiteral(self, node: ASTNode) -> ASTNode:
        """Returns the integer literal unchanged."""
        return node

    def _visit_FloatLiteral(self, node: ASTNode) -> ASTNode:
        """Returns the float literal unchanged."""
        return node

    def _visit_ComplexLiteral(self, node: ASTNode) -> ASTNode:
        """Returns the complex literal unchanged."""
        return node

    def _visit_StringLiteral(self, node: ASTNode) -> ASTNode:
        """Returns the string literal unchanged."""
        return node

    def _internal_VariableDeclaration(self, node: ASTNode, is_mutable: bool = True) -> None:
        """Analyzes a variable/constant declaration: redeclaration, range, and type checks.

        Defines the symbol in the current scope on success; raises
        ``SemanticError`` or ``TypeMismatchError`` otherwise.
        """
        var_name = node.value.name

        if self.current_scope.lookup(var_name):
            self._raise_error(f"Variable '{var_name}' already declared in this scope", node)

        right = ASTNode(type=ASTType.NONE_LITERAL, token=node.token, value=None, children=[])
        if len(node.children):
            right = self.visit(node.children[0])

        # Integer type range checks
        if (right.type == ASTType.INTEGER_LITERAL or right.type in INT_TYPES) and node.value.var_type in INT_TYPES:
            if node.value.var_type == TokenAnnotationTypes.INT8 and not (
                INT8_LOWER_BOUND <= int(right.value) <= INT8_UPPER_BOUND
            ):
                self._raise_error(f"Value {right.value} out of range for int8", node=node)

            if node.value.var_type == TokenAnnotationTypes.INT32 and not (
                INT32_LOWER_BOUND <= int(right.value) <= INT32_UPPER_BOUND
            ):
                self._raise_error(f"Value {right.value} out of range for int32", node=node)

            if node.value.var_type == TokenAnnotationTypes.INT64 and not (
                INT64_LOWER_BOUND <= int(right.value) <= INT64_UPPER_BOUND
            ):
                self._raise_error(f"Value {right.value} out of range for int64", node=node)

            self.current_scope.define(
                var_name,
                SymbolVar(
                    name=var_name,
                    type=node.value.var_type,
                    value=right.value,
                    is_mutable=is_mutable,
                    is_initialized=True,
                ),
            )
            return

        # Float type range checks
        if (right.type == ASTType.FLOAT_LITERAL or right.type in FLOAT_TYPES) and node.value.var_type in FLOAT_TYPES:
            if node.value.var_type == TokenAnnotationTypes.FLOAT32 and not (
                FLOAT32_LOWER_BOUND <= float(right.value) <= FLOAT32_UPPER_BOUND
            ):
                self._raise_error(f"Value {right.value} out of range for float32", node=node)

            if node.value.var_type == TokenAnnotationTypes.FLOAT64 and not (
                FLOAT64_LOWER_BOUND <= float(right.value) <= FLOAT64_UPPER_BOUND
            ):
                self._raise_error(f"Value {right.value} out of range for float64", node=node)

            self.current_scope.define(
                var_name,
                SymbolVar(
                    name=var_name,
                    type=node.value.var_type,
                    value=right.value,
                    is_mutable=is_mutable,
                    is_initialized=True,
                ),
            )
            return

        # Type matching
        if node.value.var_type == TYPE_PARSE.get(right.type):
            self.current_scope.define(
                var_name,
                SymbolVar(
                    name=var_name,
                    type=node.value.var_type,
                    value=right.value,
                    is_mutable=is_mutable,
                    is_initialized=True,
                ),
            )
            return

        self._raise_error(
            f"Cannot assign {str(TYPE_PARSE[right.type]).lower()} to {node.value.var_type.lower()}",
            node,
            TypeMismatchError,
        )

    def _visit_VariableDeclaration(self, node: ASTNode) -> None:
        """Analyzes a ``let`` declaration as mutable."""
        self._internal_VariableDeclaration(node, is_mutable=True)

    def _visit_ConstantDeclaration(self, node: ASTNode) -> None:
        """Analyzes a ``const`` declaration as immutable."""
        self._internal_VariableDeclaration(node, is_mutable=False)

    def _visit_Identifier(self, node: ASTNode) -> ASTNode:
        """Resolves an identifier against the symbol table.

        Raises ``SemanticError`` if the name is not declared in any scope.
        """
        symbol = self.current_scope.lookup(node.value)

        if symbol is None:
            self._raise_error(f"Undefined variable '{node.value}'", node=node)

        # Return a node with the resolved type
        return ASTNode(type=ASTType.IDENTIFIER, value=node.value, token=node.token, children=[])

    def _visit_AssignmentExpression(self, node: ASTNode) -> None:
        """Analyzes an assignment: valid target, mutability, and type match.

        Raises ``SemanticError`` for invalid targets or const reassignment;
        ``TypeMismatchError`` when the value type differs from the declared type.
        """
        left = node.children[0]
        right = self.visit(node.children[1])

        # Check if left is an identifier
        if left.type != ASTType.IDENTIFIER:
            self._raise_error("Invalid assignment target", node=left)

        # Check if variable exists and is mutable
        symbol = self.current_scope.lookup(left.value)
        if symbol is None:
            self._raise_error(f"Undefined variable '{left.value}'", node=left)

        if not symbol.is_mutable:
            self._raise_error(f"Cannot assign to constant variable '{left.value}'", node=left)

        # Type check
        right_type = TYPE_PARSE.get(right.type, TokenAnnotationTypes.NONE)
        if symbol.type != right_type and right_type != TokenAnnotationTypes.NONE:
            self._raise_error(f"Cannot assign {right_type.lower()} to {symbol.type.lower()}", node, TypeMismatchError)

    def _visit_BinaryExpression(self, node: ASTNode) -> ASTNode:
        """Analyzes a binary operation: operand types and numeric promotion.

        Returns a synthetic node typed as the promoted result
        (complex > float64 > float32 > int64). Raises ``TypeMismatchError``
        when operand types are incompatible.
        """
        left = self.visit(node.children[0])
        right = self.visit(node.children[1])

        # Check type compatibility
        left_type = left.type
        if left.type is ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(left.value)
            if symbol is None:
                self._raise_error(f"Undefined variable '{left.value}'", node=left)
            left_type = symbol.type
        elif not isinstance(left_type, TokenAnnotationTypes):
            left_type = TYPE_PARSE.get(left.type, TokenAnnotationTypes.NONE)

        right_type = right.type
        if right.type is ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(right.value)
            if symbol is None:
                self._raise_error(f"Undefined variable '{right.value}'", node=right)
            right_type = symbol.type
        elif not isinstance(right_type, TokenAnnotationTypes):
            right_type = TYPE_PARSE.get(right.type, TokenAnnotationTypes.NONE)

        if left_type != right_type:
            if left_type not in NUMERIC_TYPES or right_type not in NUMERIC_TYPES:
                self._raise_error(
                    f"Cannot perform operation '{node.value}' between {left_type.lower()} and {right_type.lower()}",
                    node,
                    TypeMismatchError,
                )

        final_type = left_type
        if left_type in NUMERIC_TYPES or right_type in NUMERIC_TYPES:
            # Promote to the more general type
            if TokenAnnotationTypes.COMPLEX in (left_type, right_type):
                final_type = TokenAnnotationTypes.COMPLEX
            elif TokenAnnotationTypes.FLOAT64 in (left_type, right_type):
                final_type = TokenAnnotationTypes.FLOAT64
            elif TokenAnnotationTypes.FLOAT32 in (left_type, right_type):
                final_type = TokenAnnotationTypes.FLOAT32
            elif TokenAnnotationTypes.INT64 in (left_type, right_type):
                final_type = TokenAnnotationTypes.INT64

        # Return node with inferred type (use the more specific type)
        return ASTNode(
            type=final_type,
            value=[left.value, node.value, right.value],
            token=node.token,
            children=[],
        )

    def _visit_FunctionDeclaration(self, node: ASTNode) -> None:
        """Analyzes a function body in a new scope with parameters predefined."""
        # Enter new scope
        previous_scope = self.current_scope
        self.current_scope = SymbolTable(enclosing_scope=previous_scope)

        # Add parameters to scope
        for param in node.value.params:
            self.current_scope.define(
                param.name,
                SymbolVar(
                    name=param.name,
                    type=param.value,
                    is_mutable=True,
                    is_initialized=True,
                ),
            )

        # Analyze function body
        for child in node.children:
            self.visit(child)

        self.scopes.append(self.current_scope)
        self.current_scope = previous_scope

    def _visit_MainDeclaration(self, node: ASTNode) -> None:
        """Analyzes the main function body in a new scope."""
        # --- SCOPE MANAGEMENT: ENTER SCOPE ---
        previous_scope = self.current_scope
        self.current_scope = SymbolTable(enclosing_scope=previous_scope)
        self.current_scope.define(
            node.value.name,
            SymbolVar(
                name=node.value.name,
                type=node.value.return_type if node.value.return_type else TokenAnnotationTypes.NONE,
                is_mutable=False,
                is_initialized=True,
            ),
        )

        for child in node.children:
            self.visit(child)

        self.scopes.append(self.current_scope)

        # --- SCOPE MANAGEMENT: EXIT SCOPE ---
        self.current_scope = previous_scope

    def analyze(self) -> dict[str, Any]:
        """Analyzes all top-level nodes and returns the AST unchanged.

        Raises ``SemanticError`` (or a subclass) on the first failure.
        """
        for node in self._ast.get("body", []):
            self.visit(node)
        return self._ast
