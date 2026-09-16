"""Shared semantic-analyzer context, visitor dispatch, and recovery."""

from __future__ import annotations

from typing import Any, Callable

from src.analyzer.result import AnalysisResult
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, SymbolTable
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
    ProtocolType,
    FunctionType,
    GenericType,
    MapType,
    TupleType,
    OptionType,
    ResultType,
    UnionType,
    UnknownType,
    TypeParameterType,
    can_assign,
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
        self._protocol_self_type: SemanticType | None = None

    def _raise_error(
        self,
        message: str,
        node: ASTNode | None,
        error_class: type[SemanticError] = SemanticError,
    ) -> None:
        raise error_class(
            message,
            line=node.token.line if node and node.token else None,
            column=node.token.column if node and node.token else None,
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
                if self._protocol_self_type is not None:
                    return self._protocol_self_type
                return self._class_stack[-1].type if self._class_stack else UnknownType("Self outside class")
            parameter = self._lookup_type_parameter(type_name)
            if parameter is not None:
                return parameter
            symbol = self.current_scope.lookup(type_name)
            if isinstance(symbol, ProtocolSymbol):
                if symbol.type_parameters:
                    self._raise_error(
                        f"Generic type '{type_name}' expects {len(symbol.type_parameters)} argument(s), got 0",
                        node=None,
                    )
                return symbol.type
            return symbol.type if isinstance(symbol, ClassSymbol) else ClassType(type_name)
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

    def _type_parameter_bound(self, name: str) -> ProtocolSymbol | None:
        """Find protocol bound declared by the active function or class."""
        if self._class_stack:
            class_symbol = self._class_stack[-1]
            method = class_symbol.methods.get(self._current_function_name)
            if method and name in method.type_parameters:
                index = method.type_parameters.index(name)
                bound = method.type_parameter_bounds[index]
                symbol = (
                    self.current_scope.lookup(bound.value if isinstance(bound, ASTNode) else bound) if bound else None
                )
                return symbol if isinstance(symbol, ProtocolSymbol) else None
            if name in class_symbol.type_parameters:
                index = class_symbol.type_parameters.index(name)
                bound = class_symbol.type_parameter_bounds[index]
                symbol = (
                    self.current_scope.lookup(bound.value if isinstance(bound, ASTNode) else bound) if bound else None
                )
                return symbol if isinstance(symbol, ProtocolSymbol) else None
        symbol = self.current_scope.lookup(self._current_function_name)
        if isinstance(symbol, FunctionSymbol) and name in symbol.type_parameters:
            index = symbol.type_parameters.index(name)
            bound = symbol.type_parameter_bounds[index]
            candidate = (
                self.current_scope.lookup(bound.value if isinstance(bound, ASTNode) else bound) if bound else None
            )
            return candidate if isinstance(candidate, ProtocolSymbol) else None
        return None

    def _type_parameter_bound_type(self, name: str) -> SemanticType | None:
        """Resolve the full protocol bound, including its type arguments."""
        if self._class_stack:
            class_symbol = self._class_stack[-1]
            method = class_symbol.methods.get(self._current_function_name)
            owner = method if method is not None and name in method.type_parameters else class_symbol
            if name in owner.type_parameters:
                index = owner.type_parameters.index(name)
                bound = owner.type_parameter_bounds[index]
                return self._type_from_ast(bound) if isinstance(bound, ASTNode) else self._annotation_type(None, bound)
        symbol = self.current_scope.lookup(self._current_function_name)
        if isinstance(symbol, FunctionSymbol) and name in symbol.type_parameters:
            index = symbol.type_parameters.index(name)
            bound = symbol.type_parameter_bounds[index]
            return self._type_from_ast(bound) if isinstance(bound, ASTNode) else self._annotation_type(None, bound)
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
            if isinstance(symbol, ProtocolSymbol) and symbol.type_parameters:
                self._raise_error(
                    f"Generic type '{value}' expects {len(symbol.type_parameters)} argument(s), got 0", node
                )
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
            self._validate_type_parameter_bounds(symbol, dict(zip(symbol.type_parameters, args, strict=True)), node)
            return GenericType(symbol.type, args)
        if isinstance(symbol, ProtocolSymbol):
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node)
            self._validate_type_parameter_bounds(symbol, dict(zip(symbol.type_parameters, args, strict=True)), node)
            return GenericType(symbol.type, args)
        if symbol is not None:
            self._raise_error(f"'{value}' is not a generic type", node)
        self._raise_error(f"Unknown generic type '{value}'", node)
        return UnknownType(f"unknown generic type: {value}")

    def _is_assignable(self, target: SemanticType, value: SemanticType, node: ASTNode | None = None) -> bool:
        if target == value:
            return True
        if isinstance(target, ProtocolType):
            self._validate_protocol_conformance(target, value, node)
            return True
        if isinstance(target, GenericType) and isinstance(target.base, ProtocolType):
            self._validate_protocol_conformance(target.base, value, node, target.arguments)
            return True
        if isinstance(target, CollectionType) and isinstance(value, CollectionType):
            return target.name.split("[", 1)[0] == value.name.split("[", 1)[0] and self._is_assignable(
                target.element, value.element, node
            )
        if isinstance(target, MapType) and isinstance(value, MapType):
            return self._is_assignable(target.key, value.key, node) and self._is_assignable(
                target.value, value.value, node
            )
        if isinstance(target, OptionType) and isinstance(value, OptionType):
            return self._is_assignable(target.inner, value.inner, node)
        if isinstance(target, ResultType) and isinstance(value, ResultType):
            return self._is_assignable(target.success, value.success, node) and self._is_assignable(
                target.error, value.error, node
            )
        if isinstance(target, TupleType) and isinstance(value, TupleType):
            return len(target.elements) == len(value.elements) and all(
                self._is_assignable(expected, actual, node)
                for expected, actual in zip(target.elements, value.elements, strict=True)
            )
        if isinstance(target, UnionType):
            for member in target.members:
                try:
                    if self._is_assignable(member, value, node):
                        return True
                except SemanticError:
                    continue
            return False
        if isinstance(value, UnionType):
            return all(self._is_assignable(target, member, node) for member in value.members)
        return can_assign(target, value)

    def _validate_protocol_conformance(
        self,
        protocol_type: ProtocolType,
        value_type: SemanticType,
        node: ASTNode | None,
        protocol_arguments: tuple[SemanticType, ...] = (),
    ) -> None:
        actual_type = value_type.base if isinstance(value_type, GenericType) else value_type
        if not isinstance(actual_type, ClassType):
            self._raise_error(f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'", node)
        class_symbol = self.current_scope.lookup(actual_type.name)
        protocol_symbol = self.current_scope.lookup(protocol_type.name)
        if not isinstance(class_symbol, ClassSymbol) or not isinstance(protocol_symbol, ProtocolSymbol):
            self._raise_error(f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'", node)
        bindings = dict(zip(protocol_symbol.type_parameters, protocol_arguments, strict=True))
        bindings["Self"] = class_symbol.type
        for name, field in protocol_symbol.attributes.items():
            actual = next(
                (
                    owner.attributes[name]
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(owner := self.current_scope.lookup(owner_name), ClassSymbol)
                    and name in owner.attributes
                ),
                None,
            )
            if actual is None:
                self._raise_error(f"Protocol '{protocol_type.name}' requires field '{name}'", node)
            owner_name = next(
                (
                    owner_name
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(owner := self.current_scope.lookup(owner_name), ClassSymbol)
                    and name in owner.attributes
                ),
                class_symbol.name,
            )
            actual_type = self._substitute_type(
                actual.type, self._base_type_bindings(class_symbol, owner_name, value_type)
            )
            if not self._protocol_types_match(field.type, actual_type, bindings):
                self._raise_error(f"Protocol '{protocol_type.name}' field '{name}' has incompatible type", node)
        for name, method in protocol_symbol.methods.items():
            actual = next(
                (
                    owner.methods[name]
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(owner := self.current_scope.lookup(owner_name), ClassSymbol) and name in owner.methods
                ),
                None,
            )
            if actual is None:
                self._raise_error(f"Protocol '{protocol_type.name}' requires method '{name}'", node)
            expected = self._substitute_protocol_type(method.type, bindings)
            owner_name = next(
                (
                    owner_name
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(owner := self.current_scope.lookup(owner_name), ClassSymbol) and name in owner.methods
                ),
                class_symbol.name,
            )
            actual_signature = self._substitute_type(
                actual.type, self._base_type_bindings(class_symbol, owner_name, value_type)
            )
            if actual.declaration is not None and actual.declaration.value.fn.params:
                params = list(actual_signature.parameters)
                if actual.declaration.value.fn.params[0].name == "self":
                    params[0] = class_symbol.type
                actual_signature = FunctionType(
                    actual_signature.name,
                    tuple(params),
                    actual_signature.returns,
                    actual_signature.parameter_names,
                    actual_signature.defaults,
                )
            if not self._protocol_types_match(expected, actual_signature, bindings):
                self._raise_error(f"Protocol '{protocol_type.name}' method '{name}' has incompatible signature", node)

    def _substitute_protocol_type(self, semantic_type: SemanticType, bindings: dict[str, SemanticType]) -> SemanticType:
        return self._substitute_type(semantic_type, bindings)

    def _protocol_types_match(
        self, expected: SemanticType, actual: SemanticType, bindings: dict[str, SemanticType]
    ) -> bool:
        expected = self._substitute_protocol_type(expected, bindings)
        if isinstance(expected, ProtocolType) or (
            isinstance(expected, GenericType) and isinstance(expected.base, ProtocolType)
        ):
            try:
                return self._is_assignable(expected, actual)
            except SemanticError:
                return False
        return can_assign(expected, actual) and can_assign(actual, expected)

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
