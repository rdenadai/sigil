"""Semantic checks for `test` declarations and the `assert_eq`, `assert_ne`, and `assert_matches` builtins."""

from __future__ import annotations

from typing import Any

from src.analyzer.symbols import FunctionSymbol, linkable_codegen_name
from src.analyzer.types import BOOL, NONE, FunctionType, UnknownType
from src.lexer import TokenOperator
from src.parser.schema import ASTNode, ASTType

ASSERT_COMPARISONS = {"assert_eq": TokenOperator.EQUAL_EQUAL, "assert_ne": TokenOperator.NOT_EQUAL}


class TestingAnalyzerMixin:
    def _visit_TestDeclaration(self: Any, node: ASTNode) -> ASTNode:
        """Check a test body like `fn () -> None`, under a name no program can call."""
        tests = [item for item in self._ast.get("body", []) if item.type == ASTType.TEST_DECLARATION]
        if next(item for item in tests if item.value == node.value) is not node:
            self._raise_error(f"Duplicate test name '{node.value}'", node, code="E0360")
        function = node.children[0]
        name = function.value.name
        symbol = FunctionSymbol(name, FunctionType(name, (), NONE), declaration=function)
        symbol.codegen_name = linkable_codegen_name(self._module_namespace, f"test.{tests.index(node)}")
        self.current_scope.define(name, symbol)
        self._mark_async_test(function)
        self._visit_FunctionDeclaration(function)
        return node

    def _visit_CallExpression(self: Any, node: ASTNode) -> ASTNode:
        if "assert_pattern" in node.metadata:
            return self._visit_assert_matches(node)
        operator = ASSERT_COMPARISONS.get(str(node.value))
        # A program may declare its own `assert_eq`, which then replaces the builtin.
        if operator is None or self.current_scope.lookup(str(node.value)) is not None:
            return super()._visit_CallExpression(node)  # type: ignore[misc]
        if len(node.children) != 2 or any(
            child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for child in node.children
        ):
            self._raise_error(f"{node.value} expects two positional arguments: actual and expected", node, code="E0306")
        # The operands follow the rules of `==`, literal adoption included.
        comparison = ASTNode(ASTType.LOGICAL_EXPRESSION, operator, node.children, node.token)
        self.visit(comparison)
        result = self._node_type(comparison)
        if result != BOOL and not isinstance(result, UnknownType):
            self._raise_error(f"{node.value} requires operands that compare to bool, got {result}", node, code="E0300")
        node.metadata["assert_comparison"] = comparison
        self._record_type(node, NONE)
        return node

    def _visit_assert_matches(self: Any, node: ASTNode) -> ASTNode:
        """Check the value, then the pattern against its type; the pattern's bindings end with the call."""
        if self.current_scope.lookup("assert_matches") is not None:
            # The parser already read the second argument as a pattern, so the call cannot reach a program function.
            self._raise_error(
                "assert_matches is a builtin that takes a pattern; rename the program's function", node, code="E0360"
            )
        value = self._visit_expecting(node.children[0], None)
        previous_scope = self.current_scope
        self._enter_scope()
        try:
            self._analyze_pattern(node.metadata["assert_pattern"], self._node_type(value))
        finally:
            self._leave_scope(previous_scope)
        if self._pending_initializer_effects(node.metadata["assert_pattern"]):
            # Effect lowering only rewrites the value; a pattern is matched where it stands.
            self._raise_error(
                "An assert_matches pattern cannot perform an effect; bind the value with let first", node, code="E0375"
            )
        self._record_type(node, NONE)
        return node


__all__ = ["ASSERT_COMPARISONS", "TestingAnalyzerMixin"]
