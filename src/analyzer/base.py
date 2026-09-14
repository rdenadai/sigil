"""Shared semantic-analyzer context, visitor dispatch, and recovery."""

from __future__ import annotations

from typing import Any, Callable

from src.analyzer.result import AnalysisResult
from src.analyzer.symbols import ClassSymbol, SymbolTable
from src.analyzer.types import (
    BOOL,
    BYTE,
    CALLABLE,
    COMPLEX,
    ELLIPSIS,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    OBJECT,
    STRING,
    SemanticType,
    CollectionType,
    ClassType,
    FunctionType,
    GenericType,
    MapType,
    TupleType,
    OptionType,
    ResultType,
    UnionType,
    UnknownType,
    TypeParameterType,
)
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer.token import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType


ANNOTATION_TYPES = {
    TokenAnnotationTypes.BOOL: BOOL,
    TokenAnnotationTypes.BYTE: BYTE,
    TokenAnnotationTypes.INT8: INT8,
    TokenAnnotationTypes.INT32: INT32,
    TokenAnnotationTypes.INT64: INT64,
    TokenAnnotationTypes.FLOAT32: FLOAT32,
    TokenAnnotationTypes.FLOAT64: FLOAT64,
    TokenAnnotationTypes.COMPLEX: COMPLEX,
    TokenAnnotationTypes.STRING: STRING,
    TokenAnnotationTypes.NONE: NONE,
    TokenAnnotationTypes.ELLIPSIS: ELLIPSIS,
    TokenAnnotationTypes.OBJECT: OBJECT,
    TokenAnnotationTypes.CALLABLE: CALLABLE,
}

LITERAL_TYPES = {
    ASTType.BOOLEAN_LITERAL: BOOL,
    ASTType.BYTE_LITERAL: BYTE,
    ASTType.INTEGER_LITERAL: INT32,
    ASTType.FLOAT_LITERAL: FLOAT32,
    ASTType.COMPLEX_LITERAL: COMPLEX,
    ASTType.STRING_LITERAL: STRING,
    ASTType.NONE_LITERAL: NONE,
    ASTType.ELLIPSIS_LITERAL: ELLIPSIS,
    ASTType.OBJECT_LITERAL: OBJECT,
    ASTType.CALLABLE_LITERAL: CALLABLE,
}


class NodeVisitor:
    """Dispatch AST nodes to ``_visit_<ASTType>`` methods."""

    def visit(self, node: ASTNode) -> Any:
        node_name = node.type.value if isinstance(node.type, ASTType) else str(node.type)
        visitor: Callable[[ASTNode], Any] = getattr(self, f"_visit_{node_name}", self.generic_visit)
        return visitor(node)

    def generic_visit(self, node: ASTNode) -> Any:
        self._raise_error(f"No semantic visitor for {node.type}", node)


class AnalyzerBase(NodeVisitor):
    """State shared by the analyzer's expression and statement mixins."""

    def __init__(self, ast: dict[str, Any]) -> None:
        """Initialize shared semantic-analysis state."""
        self._ast = ast
        self.current_scope = SymbolTable()
        self.scopes: list[SymbolTable] = []
        self.node_types: dict[int, SemanticType] = {}
        self.diagnostics: list[SemanticError] = []
        self._function_return_types: list[SemanticType] = []
        self._current_function_name: str | None = None
        self._main_returns_status = False
        self._constructor_initialized_fields: set[str] | None = None
        self._constructor_assigned_fields: set[str] | None = None
        self._constructor_explicit_fields: set[str] | None = None
        self._checking_assignment_target = False
        self._loop_depth = 0
        self._class_stack: list[Any] = []
        self._error_nodes: set[int] = set()
        self.modules: dict[str, Any] = {}
        self._type_parameters: list[dict[str, TypeParameterType]] = []
        self._expected_expression_type: SemanticType | None = None

    def _raise_error(
        self,
        message: str,
        node: ASTNode,
        error_class: type[SemanticError] = SemanticError,
    ) -> None:
        raise error_class(
            message,
            line=node.token.line if node.token else None,
            column=node.token.column if node.token else None,
        )

    def _record_type(self, node: ASTNode, semantic_type: SemanticType) -> SemanticType:
        self.node_types[id(node)] = semantic_type
        return semantic_type

    def _node_type(self, node: ASTNode) -> SemanticType:
        return self.node_types.get(id(node), UnknownType("untyped expression"))

    def _contains_unknown(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, UnknownType):
            return True
        for attribute in ("inner", "success", "error", "element", "key", "value", "members", "elements", "arguments"):
            value = getattr(semantic_type, attribute, None)
            if isinstance(value, tuple) and any(self._contains_unknown(item) for item in value):
                return True
            if isinstance(value, SemanticType) and self._contains_unknown(value):
                return True
        return False

    def _annotation_type(self, annotation: Any, type_name: str | None = None) -> SemanticType:
        """Resolve an annotation and optional named type to a semantic type."""
        if type_name:
            if type_name == "Self":
                return self._class_stack[-1].type if self._class_stack else UnknownType("Self outside class")
            parameter = self._lookup_type_parameter(type_name)
            if parameter is not None:
                return parameter
            return ClassType(type_name)
        if annotation in ANNOTATION_TYPES:
            return ANNOTATION_TYPES[annotation]
        return UnknownType(f"unknown annotation: {annotation}")

    def _push_type_parameters(self, names: tuple[str, ...]) -> None:
        self._type_parameters.append({name: TypeParameterType(name) for name in names})

    def _pop_type_parameters(self) -> None:
        self._type_parameters.pop()

    def _type_parameter_names(self, names: tuple[str, ...], node: ASTNode) -> tuple[str, ...]:
        seen: set[str] = set()
        for name in names:
            if name in seen:
                self._raise_error(f"Duplicate type parameter '{name}'", node)
            seen.add(name)
        return names

    def _lookup_type_parameter(self, name: str) -> TypeParameterType | None:
        for parameters in reversed(self._type_parameters):
            if name in parameters:
                return parameters[name]
        return None

    def _validate_named_type(self, type_name: str, node: ASTNode) -> SemanticType:
        """Resolve a declared named type or raise an analysis error."""
        if type_name == "Self":
            if self._class_stack:
                return self._class_stack[-1].type
            self._raise_error("'Self' is only valid inside a class", node)
        parameter = self._lookup_type_parameter(type_name)
        if parameter is not None:
            return parameter
        symbol = self.current_scope.lookup(type_name)
        if symbol is None:
            self._raise_error(f"Unknown type '{type_name}'", node)
        return symbol.type

    def _declared_type(self, declaration: Any) -> SemanticType:
        declared = getattr(declaration, "declared_type", None)
        if declared is not None:
            return self._type_from_ast(declared)
        return self._annotation_type(declaration.var_type, declaration.type_name)

    def _type_from_ast(self, node: ASTNode) -> SemanticType:
        value = node.value
        if node.type == ASTType.IDENTIFIER:
            if value in ANNOTATION_TYPES:
                return self._annotation_type(value)
            if str(value).lower() in {"option", "result", "union"}:
                return UnknownType(f"generic type requires arguments: {value}")
            parameter = self._lookup_type_parameter(str(value))
            if parameter is not None:
                return parameter
            symbol = self.current_scope.lookup(str(value))
            return symbol.type if symbol is not None else UnknownType(f"unknown type: {value}")
        if node.type != ASTType.GENERIC_TYPE:
            return UnknownType(f"invalid type node: {node.type}")
        name = value.name.lower() if hasattr(value, "name") else str(value).lower()
        args = tuple(self._type_from_ast(child) for child in node.children)
        if name in {"list", "array", "set"} and len(args) == 1:
            return CollectionType(name, args[0])
        if name == "map" and len(args) == 2:
            return MapType(args[0], args[1])
        if name == "tuple":
            return TupleType(args, variadic=False)
        if name == "option" and len(args) == 1:
            return OptionType(args[0])
        if name == "result" and len(args) == 2:
            return ResultType(args[0], args[1])
        if name == "union":
            return UnionType(args)
        if name == "callable" and len(args) >= 1:
            return FunctionType("callable", args[:-1], args[-1])
        symbol = self.current_scope.lookup(str(value))
        if isinstance(symbol, ClassSymbol) and symbol.type_parameters:
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node)
            for argument, argument_node in zip(args, node.children, strict=True):
                if isinstance(argument, UnknownType) and argument_node.type == ASTType.IDENTIFIER:
                    self._raise_error(f"Unknown type '{argument_node.value}'", argument_node)
            return GenericType(symbol.type, args)
        if symbol is not None:
            self._raise_error(f"'{value}' is not a generic type", node)
        self._raise_error(f"Unknown generic type '{value}'", node)
        return UnknownType(f"unknown generic type: {value}")

    def _safe_visit(self, node: ASTNode) -> Any:
        try:
            return self.visit(node)
        except SemanticError as error:
            self.diagnostics.append(error)
            self._error_nodes.add(id(node))
            self._record_type(node, UnknownType(error.message))
            return node

    def _enter_scope(self) -> SymbolTable:
        self.current_scope = self.current_scope.child()
        self.scopes.append(self.current_scope)
        return self.current_scope

    def _leave_scope(self, previous_scope: SymbolTable) -> None:
        self.current_scope = previous_scope

    def _finish(self) -> AnalysisResult:
        if self.diagnostics:
            raise SemanticExceptionGroup("Semantic analysis errors occurred", self.diagnostics)
        return AnalysisResult(
            self._ast,
            node_types=self.node_types,
            symbols=self.current_scope.symbols,
            scopes=self.scopes,
            diagnostics=self.diagnostics,
        )

    def analyze(self) -> AnalysisResult:
        for node in self._ast.get("body", []):
            self._safe_visit(node)
        return self._finish()


__all__ = ["ANNOTATION_TYPES", "AnalyzerBase", "LITERAL_TYPES", "NodeVisitor"]
