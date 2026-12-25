"""Semantic checks for `test` declarations and the `assert_eq`, `assert_ne`, and `assert_matches` builtins."""

from __future__ import annotations

from typing import Any

from src.analyzer.standard import standard_functions
from src.analyzer.symbols import FunctionSymbol, linkable_codegen_name
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    UNKNOWN,
    ArrayType,
    CollectionType,
    FunctionType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    UnknownType,
    is_json,
)
from src.lexer import TokenOperator
from src.parser.properties import generator_name
from src.parser.schema import ASTNode, ASTType, ASTTypeValue

ASSERT_COMPARISONS = {"assert_eq": TokenOperator.EQUAL_EQUAL, "assert_ne": TokenOperator.NOT_EQUAL}

GENERATED_SCALARS = frozenset({NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING})


def without_generator(kind: SemanticType) -> SemanticType | None:
    """The first part of a type that no builtin generator makes, or None when there is one for all of it."""
    if kind.wide is not None:
        missing = without_generator(kind.wide)
        return kind if missing == kind.wide else missing
    if kind in GENERATED_SCALARS or is_json(kind):
        return None
    parts: tuple[SemanticType, ...]
    if isinstance(kind, (ArrayType, CollectionType)):
        parts = (kind.element,)
    elif isinstance(kind, MapType):
        parts = (kind.key, kind.value)
    elif isinstance(kind, TupleType):
        parts = kind.elements
    elif isinstance(kind, OptionType):
        parts = (kind.inner,)
    elif isinstance(kind, ResultType):
        parts = (kind.success, kind.error)
    elif isinstance(kind, UnionType):
        parts = kind.members
    else:
        return kind
    return next((missing for part in parts if (missing := without_generator(part)) is not None), None)


class TestingAnalyzerMixin:
    def _visit_TestDeclaration(self: Any, node: ASTNode) -> ASTNode:
        """Check a test body like a function that returns None, under a name no program can call."""
        tests = [item for item in self._ast.get("body", []) if item.type == ASTType.TEST_DECLARATION]
        if next(item for item in tests if item.value == node.value) is not node:
            self._raise_error(f"Duplicate test name '{node.value}'", node, code="E0360")
        function = node.children[0]
        name = function.value.name
        parameters = tuple(self._parameter_type(param) for param in function.value.params)
        names = tuple(param.name for param in function.value.params)
        symbol = FunctionSymbol(name, FunctionType(name, parameters, NONE, names), declaration=function)
        symbol.codegen_name = linkable_codegen_name(self._module_namespace, f"test.{tests.index(node)}")
        self.current_scope.define(name, symbol)
        self._mark_async_test(function)
        self._visit_FunctionDeclaration(function)
        explicit = {generator.value.name for generator in node.children[1:]}
        for param, kind in zip(function.value.params, parameters, strict=True):
            if generator_name(name, param.name) not in explicit and not isinstance(kind, UnknownType):
                self._check_builtin_generator(param.name, kind, node)
        for index, generator in enumerate(node.children[1:]):
            codegen_name = f"test.{tests.index(node)}.from.{index}"
            self._visit_generator(generator, linkable_codegen_name(self._module_namespace, codegen_name))
        return node

    def _parameter_type(self: Any, param: ASTTypeValue) -> SemanticType:
        if param.declared_type is not None:
            return self._type_from_ast(param.declared_type)
        return self._annotation_type(param.value, param.type_name)

    def _check_builtin_generator(self: Any, name: str, kind: SemanticType, node: ASTNode) -> None:
        missing = without_generator(kind)
        if missing is not None:
            self._raise_error(
                f"Test parameter '{name}' has no builtin generator for '{missing}'",
                node,
                code="E0396",
                help=f"Name a generator, as in `{name}: {kind} from values()`, "
                "where `values` draws with std.language.testing.Draw",
            )

    def _visit_generator(self: Any, generator: ASTNode, codegen_name: str) -> None:
        """Check one explicit generator; its handler calls the natives that read the case's choices."""
        for native in standard_functions("std.language.testing"):
            self.current_scope.define(f".{native.name}", native)
        name = generator.value.name
        node = generator.value.return_type_node
        returns = (
            self._type_from_ast(node)
            if node is not None
            else self._annotation_type(generator.value.return_type, generator.value.return_type_name)
        )
        symbol = FunctionSymbol(name, FunctionType(name, (), returns), declaration=generator, codegen_name=codegen_name)
        self.current_scope.define(name, symbol)
        errors = len(self.diagnostics)
        self._visit_FunctionDeclaration(generator)
        if isinstance(symbol.type, FunctionType) and symbol.type.effects:
            self._raise_error(
                "A generator can perform only Draw, so that a case depends on its choices alone",
                generator,
                code="E0375",
            )
        # Codegen does not wrap the result of a `handle` in an Option or a Union.
        source = generator.children[0].children[0].children[0]
        given = self._node_type(source)
        fits = given in (returns, NONE, UNKNOWN) or len(self.diagnostics) > errors  # Or the reason is reported.
        if isinstance(returns, (OptionType, UnionType)) and not fits:
            self._raise_error(
                f"The generator gives {given}, not {returns}",
                source,
                code="E0300",
                help=f"Call a function that returns {returns}: give its value a name with `let value: {returns} = ...`, "
                "then return that",
            )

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
        for operand in node.children:
            self._note_reported(self._node_type(operand))  # A failed assertion shows the operands that have a text.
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
            self._note_reported(self._node_type(value))  # A failed assertion shows the value if it has a text.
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
