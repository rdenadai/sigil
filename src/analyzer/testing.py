"""Semantic checks for `test` declarations and the `assert_eq`/`assert_ne` builtins."""

from __future__ import annotations

from typing import Any

from src.analyzer.symbols import FunctionSymbol, linkable_codegen_name
from src.analyzer.types import BOOL, NONE, FunctionType, UnknownType, is_printable
from src.lexer import TokenOperator
from src.parser.schema import ASTNode, ASTType

ASSERT_COMPARISONS = {"assert_eq": TokenOperator.EQUAL_EQUAL, "assert_ne": TokenOperator.NOT_EQUAL}


class TestingAnalyzerMixin:
    def _visit_TestDeclaration(self: Any, node: ASTNode) -> ASTNode:
        """Check a test body like `fn () -> None`, under a name no program can call."""
        tests = [item for item in self._ast.get("body", []) if item.type == ASTType.TEST_DECLARATION]
        if next(item for item in tests if item.value == node.value) is not node:
            self._raise_error(f"Duplicate test name '{node.value}'", node)
        function = node.children[0]
        name = function.value.name
        symbol = FunctionSymbol(name, FunctionType(name, (), NONE), declaration=function)
        symbol.codegen_name = linkable_codegen_name(self._module_namespace, f"test.{tests.index(node)}")
        self.current_scope.define(name, symbol)
        self._visit_FunctionDeclaration(function)
        return node

    def _visit_CallExpression(self: Any, node: ASTNode) -> ASTNode:
        operator = ASSERT_COMPARISONS.get(str(node.value))
        # A program may declare its own `assert_eq`, which then replaces the builtin.
        if operator is None or self.current_scope.lookup(str(node.value)) is not None:
            return super()._visit_CallExpression(node)  # type: ignore[misc]
        if len(node.children) != 2 or any(
            child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for child in node.children
        ):
            self._raise_error(f"{node.value} expects two positional arguments: actual and expected", node)
        # The operands follow the rules of `==`, literal adoption included.
        comparison = ASTNode(ASTType.LOGICAL_EXPRESSION, operator, node.children, node.token)
        self.visit(comparison)
        result = self._node_type(comparison)
        if result != BOOL and not isinstance(result, UnknownType):
            self._raise_error(f"{node.value} requires operands that compare to bool, got {result}", node)
        node.metadata["assert_comparison"] = comparison
        node.metadata["assert_printable"] = all(is_printable(self._node_type(child)) for child in node.children)
        self._record_type(node, NONE)
        return node


__all__ = ["ASSERT_COMPARISONS", "TestingAnalyzerMixin"]
