"""Shared semantic-analyzer context, visitor dispatch, and recovery."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, NoReturn

from src.analyzer.records import record_dependency_order
from src.analyzer.result import AnalysisResult
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    Symbol,
    SymbolTable,
    VariableSymbol,
)
from src.analyzer.types import (
    BOOL,
    AssociatedType,
    ArrayType,
    BYTE,
    CALLABLE,
    CHAR,
    COMPLEX,
    ELLIPSIS,
    EntryType,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    IteratorType,
    JunctionType,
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
    RangeType,
    ResultType,
    RecordType,
    UnionType,
    UnknownType,
    TypeParameterType,
    can_assign,
    same_type_argument,
)
from src.analyzer.schema import SemanticError, SemanticExceptionGroup, TypeMismatchError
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
    TokenAnnotationTypes.CHAR: CHAR,
    TokenAnnotationTypes.NONE: NONE,
    TokenAnnotationTypes.ELLIPSIS: ELLIPSIS,
    TokenAnnotationTypes.OBJECT: OBJECT,
    TokenAnnotationTypes.CALLABLE: CALLABLE,
}

LITERAL_TYPES = {
    ASTType.BOOLEAN_LITERAL: BOOL,
    ASTType.BYTE_LITERAL: BYTE,
    ASTType.CHAR_LITERAL: CHAR,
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

    if TYPE_CHECKING:

        def _convert_storage(self, node: ASTNode, target: SemanticType, *, element: bool = False) -> None: ...

        def _restore_converted_operand(self, node: ASTNode) -> None: ...

    def __init__(self, ast: dict[str, Any]) -> None:
        """Initialize shared semantic-analysis state."""
        self._ast = ast
        self.current_scope = SymbolTable()
        self.scopes: list[SymbolTable] = []
        self.node_types: dict[int, SemanticType] = {}
        self.diagnostics: list[SemanticError] = []
        self._function_return_types: list[SemanticType] = []
        self._function_body_stack: list[ASTNode] = []
        self._function_integer_snapshot: tuple[SymbolTable, dict[int, tuple[VariableSymbol, int | None]]] | None = None
        self._callable_binding_bodies: dict[int, ASTNode] = {}
        self._current_function_name: str | None = None
        self._main_returns_status = False
        self._constructor_initialized_fields: set[str] | None = None
        self._constructor_assigned_fields: set[str] | None = None
        self._constructor_explicit_fields: set[str] | None = None
        self._receiver_aliases: dict[int, VariableSymbol] = {}
        self._checking_assignment_target = False
        self._loop_depth = 0
        self._class_stack: list[Any] = []
        self._error_nodes: set[int] = set()
        self.modules: dict[str, Any] = {}
        self._predeclared_imports: set[int] = set()
        self._type_parameters: list[dict[str, TypeParameterType]] = []
        self._expected_expression_type: SemanticType | None = None
        self._option_inference_nodes: dict[int, set[int]] = {}
        self._protocol_self_type: SemanticType | None = None
        self._protocol_associated_types: tuple[str, ...] = ()
        self._top_level_compile_time_values: dict[str, int] = {}
        self._signature_constants: dict[str, int] | None = None
        self._deferred_generic_collection_checks: list[tuple[ASTNode, dict[str, SemanticType], ASTNode]] = []
        self._deferred_generic_class_checks: list[tuple[ClassSymbol, dict[str, SemanticType], ASTNode]] = []
        self._deferred_generic_class_annotations: dict[
            tuple[int, tuple[SemanticType, ...]], tuple[ClassSymbol, dict[str, SemanticType], ASTNode]
        ] = {}
        self._effect_operations: dict[str, dict[str, tuple[tuple[SemanticType, ...], SemanticType]]] = {}
        self._effect_handlers: list[dict[str, set[str]]] = []
        self._effect_clauses: list[tuple[SemanticType, SemanticType]] = []
        self._handler_enclosing_functions: list[tuple[str | None, SymbolTable]] = []
        self._current_effects: frozenset[str] = frozenset()
        self._inferred_effects: list[set[str]] = []
        self._collecting_default_effects = False
        self._collecting_initializer_effects = False
        self._in_finally = False
        self._finally_catch_depth = 0
        self._pending_callable_default_checks: list[tuple[ASTNode, VariableSymbol]] = []
        self._queued_callable_default_checks: set[int] = set()
        self._reported_callable_default_checks: set[int] = set()

    def _raise_error(
        self,
        message: str,
        node: ASTNode | None,
        error_class: type[SemanticError] = SemanticError,
        *,
        code: str | None = None,
        note: str | None = None,
        help: str | None = None,
    ) -> NoReturn:
        token = node.token if node else None
        raise error_class(
            message,
            line=token.line if token else None,
            column=token.column if token else None,
            code=code,
            note=note,
            help=help,
            end_line=token.line if token and token.end_column is not None else None,
            end_column=token.end_column if token else None,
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

    def _contains_complex_value(self, semantic_type: SemanticType, seen_records: set[str] | None = None) -> bool:
        seen_records = set() if seen_records is None else seen_records
        if semantic_type == COMPLEX:
            return True
        if isinstance(semantic_type, OptionType):
            return self._contains_complex_value(semantic_type.inner, seen_records)
        if isinstance(semantic_type, ResultType):
            return self._contains_complex_value(semantic_type.success, seen_records) or self._contains_complex_value(
                semantic_type.error, seen_records
            )
        if isinstance(semantic_type, TupleType):
            return any(self._contains_complex_value(element, seen_records) for element in semantic_type.elements)
        if isinstance(semantic_type, ArrayType):
            return self._contains_complex_value(semantic_type.element, seen_records)
        if isinstance(semantic_type, CollectionType):
            return self._contains_complex_value(semantic_type.element, seen_records)
        if isinstance(semantic_type, MapType):
            return self._contains_complex_value(semantic_type.key, seen_records) or self._contains_complex_value(
                semantic_type.value, seen_records
            )
        if isinstance(semantic_type, UnionType):
            # A union stores a complex member inline by value, so only nested complex values count.
            return any(
                member != COMPLEX and self._contains_complex_value(member, seen_records)
                for member in semantic_type.members
            )
        record_type = (
            semantic_type.base
            if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
            else semantic_type
        )
        if isinstance(record_type, RecordType):
            if record_type.name in seen_records:
                return False
            record = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
                record_type.name
            )
            if not isinstance(record, RecordSymbol):
                return False
            seen_records.add(record_type.name)
            bindings = (
                dict(zip(record.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            try:
                return any(
                    self._contains_complex_value(self._substitute_type(field.type, bindings), seen_records)
                    for field in record.fields.values()
                )
            finally:
                seen_records.remove(record_type.name)
        return False

    def _reject_none_union_member(self, semantic_type: SemanticType, node: ASTNode | None) -> None:
        """Reject a union with a None member; Option already expresses an absent value."""
        if isinstance(semantic_type, UnionType) and NONE in semantic_type.members:
            self._raise_error(
                f"Union cannot include None: {semantic_type}",
                node,
                TypeMismatchError,
                code="E0300",
                help="Use Option[...] for a value that may be absent",
            )

    def _reject_complex_collection_element(self, semantic_type: SemanticType, node: ASTNode) -> None:
        if self._contains_complex_value(semantic_type):
            self._raise_error(
                "Complex values are not supported as collection elements",
                node,
                TypeMismatchError,
            )

    def _validate_complex_collection_types(self, semantic_type: SemanticType, node: ASTNode) -> None:
        if isinstance(semantic_type, (ArrayType, CollectionType)):
            self._reject_complex_collection_element(semantic_type.element, node)
            self._validate_complex_collection_types(semantic_type.element, node)
        elif isinstance(semantic_type, MapType):
            self._reject_complex_collection_element(semantic_type.key, node)
            self._reject_complex_collection_element(semantic_type.value, node)
            self._validate_complex_collection_types(semantic_type.key, node)
            self._validate_complex_collection_types(semantic_type.value, node)
        elif isinstance(semantic_type, OptionType):
            self._validate_complex_collection_types(semantic_type.inner, node)
        elif isinstance(semantic_type, ResultType):
            self._validate_complex_collection_types(semantic_type.success, node)
            self._validate_complex_collection_types(semantic_type.error, node)
        elif isinstance(semantic_type, TupleType):
            for element in semantic_type.elements:
                self._validate_complex_collection_types(element, node)
        elif isinstance(semantic_type, UnionType):
            for member in semantic_type.members:
                self._validate_complex_collection_types(member, node)
        elif isinstance(semantic_type, FunctionType):
            for parameter in semantic_type.parameters:
                self._validate_complex_collection_types(parameter, node)
            self._validate_complex_collection_types(semantic_type.returns, node)

    def _validate_specialized_generic_body(
        self,
        declaration: ASTNode,
        bindings: dict[str, SemanticType],
        call_node: ASTNode,
        seen_specializations: set[tuple[int, tuple[tuple[str, SemanticType], ...]]] | None = None,
        active_depths: dict[int, list[int]] | None = None,
    ) -> None:
        seen_specializations = set() if seen_specializations is None else seen_specializations
        active_depths = {} if active_depths is None else active_depths
        key = id(declaration), tuple(sorted(bindings.items()))
        declaration_id = id(declaration)
        specialization_depth = max((self._semantic_type_depth(value) for value in bindings.values()), default=0)
        active = active_depths.get(declaration_id, [])
        if active and specialization_depth > active[-1]:
            function = getattr(declaration.value, "fn", declaration.value)
            function_name = getattr(function, "name", "<anonymous>")
            self._raise_error(
                f"Generic specialization of '{function_name}' recursively expands type arguments",
                call_node,
                TypeMismatchError,
            )
        if key in seen_specializations:
            return
        active = active_depths.setdefault(declaration_id, [])
        active.append(specialization_depth)
        seen_specializations.add(key)
        try:
            pending_nodes = [(declaration, bindings)]
            body_types = declaration.metadata.get("specialization_node_types", {})
            while pending_nodes:
                body_node, body_bindings = pending_nodes.pop()
                if body_node.type == ASTType.MAIN_DECLARATION:
                    continue
                if body_node is not declaration and body_node.type == ASTType.FUNCTION_DECLARATION:
                    if body_node.value.type_parameters:
                        continue
                body_type = body_types.get(id(body_node), self.node_types.get(id(body_node)))
                if body_type is not None:
                    self._validate_complex_collection_types(self._substitute_type(body_type, body_bindings), call_node)
                if (check := body_node.metadata.get("deferred_element_check")) is not None:
                    method, element = check
                    element = self._substitute_type(element, body_bindings)  # type: ignore[attr-defined]
                    if not isinstance(element, TypeParameterType):
                        self._check_member_element(method, element, call_node)  # type: ignore[attr-defined]
                print_type = body_node.metadata.get("deferred_print_argument_type")
                if print_type is not None:
                    self._validate_print_argument_type(self._substitute_type(print_type, body_bindings), call_node)  # type: ignore[attr-defined]
                if body_node.type == ASTType.CALL_EXPRESSION or (
                    body_node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                    and isinstance(body_node.metadata.get("resolved_symbol"), FunctionSymbol)
                ):
                    target = body_node.metadata.get("resolved_symbol")
                    type_arguments = tuple(body_node.metadata.get("resolved_type_arguments", ()))
                    target_declaration = getattr(target, "declaration", None)
                    target_parameters = getattr(target, "type_parameters", ())
                    nested_bindings = None
                    method_body = body_node.metadata.get("specialized_method_body")
                    if method_body is not None:
                        target_declaration, method_bindings = method_body
                        nested_bindings = {
                            name: self._substitute_type(kind, body_bindings)  # type: ignore[attr-defined]
                            for name, kind in method_bindings.items()
                        }
                    elif isinstance(target_declaration, ASTNode) and type_arguments:
                        nested_bindings = {
                            name: value for name, value in body_bindings.items() if name not in target_parameters
                        }
                        concrete_arguments = tuple(
                            self._substitute_type(argument, body_bindings) for argument in type_arguments
                        )
                        nested_bindings.update(zip(target_parameters, concrete_arguments, strict=True))
                    if nested_bindings is not None and isinstance(target_declaration, ASTNode):
                        signature = body_node.metadata.get("specialized_signature")
                        if isinstance(signature, FunctionType):
                            specialized_signature = self._substitute_type(signature, body_bindings)
                            for parameter in specialized_signature.parameters:
                                self._validate_complex_collection_types(parameter, call_node)
                            self._validate_complex_collection_types(specialized_signature.returns, call_node)
                        self._validate_specialized_generic_body(
                            target_declaration, nested_bindings, call_node, seen_specializations, active_depths
                        )
                pending_nodes.extend((child, body_bindings) for child in body_node.children)
                if isinstance(body_node.value, ASTNode):
                    pending_nodes.append((body_node.value, body_bindings))
        finally:
            active.pop()
            if not active:
                del active_depths[declaration_id]

    def _semantic_type_depth(self, semantic_type: SemanticType) -> int:
        depth = 0
        for attribute in (
            "inner",
            "success",
            "error",
            "element",
            "key",
            "value",
            "members",
            "elements",
            "arguments",
            "associated_bindings",
            "parameters",
            "returns",
        ):
            value = getattr(semantic_type, attribute, None)
            if isinstance(value, SemanticType):
                depth = max(depth, self._semantic_type_depth(value))
            elif isinstance(value, tuple):
                for item in value:
                    if isinstance(item, SemanticType):
                        depth = max(depth, self._semantic_type_depth(item))
                    elif isinstance(item, tuple):
                        depth = max(
                            depth,
                            max(
                                (
                                    self._semantic_type_depth(nested)
                                    for nested in item
                                    if isinstance(nested, SemanticType)
                                ),
                                default=0,
                            ),
                        )
        return depth + 1

    def _contains_type_parameter(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, TypeParameterType):
            return True
        for attribute in (
            "inner",
            "success",
            "error",
            "element",
            "key",
            "value",
            "members",
            "elements",
            "arguments",
            "parameters",
            "returns",
        ):
            value = getattr(semantic_type, attribute, None)
            if isinstance(value, tuple) and any(self._contains_type_parameter(item) for item in value):
                return True
            if isinstance(value, SemanticType) and self._contains_type_parameter(value):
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
            if type_name in self._protocol_associated_types:
                return AssociatedType(type_name)
            symbol = self.current_scope.lookup(type_name)
            if isinstance(symbol, ProtocolSymbol):
                if symbol.type_parameters:
                    self._raise_error(
                        f"Generic type '{type_name}' expects {len(symbol.type_parameters)} argument(s), got 0",
                        node=None,
                    )
                return symbol.type
            if isinstance(symbol, RecordSymbol) and symbol.type_parameters:
                self._raise_error(
                    f"Generic type '{type_name}' expects {len(symbol.type_parameters)} argument(s), got 0",
                    node=None,
                )
            return symbol.type if isinstance(symbol, (ClassSymbol, RecordSymbol)) else ClassType(type_name)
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

    def _lookup_symbol_by_codegen_name(self, name: str) -> Symbol | None:
        scope: SymbolTable | None = self.current_scope
        seen: set[int] = set()
        while scope is not None:
            pending = list(scope.symbols.values())
            if scope is self.current_scope:
                pending.extend(getattr(self, "modules", {}).values())
            while pending:
                symbol = pending.pop()
                if id(symbol) in seen:
                    continue
                seen.add(id(symbol))
                if getattr(symbol, "codegen_name", None) == name:
                    return symbol
                if isinstance(symbol, ModuleSymbol):
                    pending.extend(symbol.members.values())
                    pending.extend(symbol.codegen_symbols.values())
            scope = scope.enclosing_scope
        return None

    def _type_parameter_bound(self, name: str) -> ProtocolSymbol | None:
        """Find protocol bound declared by the active function or class."""
        function_name = self._current_function_name
        function_scope = self.current_scope
        if function_name == "<handler>" and self._handler_enclosing_functions:
            function_name, function_scope = self._handler_enclosing_functions[-1]
        if self._class_stack:
            class_symbol = self._class_stack[-1]
            method = class_symbol.methods.get(function_name)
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
        symbol = function_scope.lookup(function_name)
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
        function_name = self._current_function_name
        function_scope = self.current_scope
        if function_name == "<handler>" and self._handler_enclosing_functions:
            function_name, function_scope = self._handler_enclosing_functions[-1]
        if self._class_stack:
            class_symbol = self._class_stack[-1]
            method = class_symbol.methods.get(function_name)
            owner = method if method is not None and name in method.type_parameters else class_symbol
            if name in owner.type_parameters:
                index = owner.type_parameters.index(name)
                bound = owner.type_parameter_bounds[index]
                return self._type_from_ast(bound) if isinstance(bound, ASTNode) else self._annotation_type(None, bound)
        symbol = function_scope.lookup(function_name)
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
            if str(value) == "Self":
                if self._protocol_self_type is not None:
                    return self._protocol_self_type
                if not self._class_stack:
                    return UnknownType("Self outside class")
                class_symbol = self._class_stack[-1]
                if not class_symbol.type_parameters:
                    return class_symbol.type
                return GenericType(
                    class_symbol.type,
                    tuple(
                        self._lookup_type_parameter(name) or TypeParameterType(name)
                        for name in class_symbol.type_parameters
                    ),
                )
            if value in ANNOTATION_TYPES:
                return self._annotation_type(value)
            if str(value).lower() in {"option", "result", "union"}:
                return UnknownType(f"generic type requires arguments: {value}")
            if str(value) == "PipelineError":
                return ClassType("PipelineError")
            parameter = self._lookup_type_parameter(str(value))
            if parameter is not None:
                return parameter
            if str(value) in self._protocol_associated_types:
                return AssociatedType(str(value))
            symbol = self.current_scope.lookup(str(value))
            if isinstance(symbol, RecordSymbol) and symbol.type_parameters:
                self._raise_error(
                    f"Generic type '{value}' expects {len(symbol.type_parameters)} argument(s), got 0", node
                )
            if isinstance(symbol, ProtocolSymbol) and symbol.type_parameters:
                self._raise_error(
                    f"Generic type '{value}' expects {len(symbol.type_parameters)} argument(s), got 0", node
                )
            return symbol.type if symbol is not None else UnknownType(f"unknown type: {value}")
        if node.type != ASTType.GENERIC_TYPE:
            return UnknownType(f"invalid type node: {node.type}")
        name = value.name.lower() if hasattr(value, "name") else str(value).lower()
        named_associated = tuple(
            (str(child.value), self._type_from_ast(child.children[0]))
            for child in node.children
            if child.type == ASTType.NAMED_ARGUMENT
        )
        if len({name for name, _ in named_associated}) != len(named_associated):
            duplicate = next(
                name for index, (name, _) in enumerate(named_associated) if name in dict(named_associated[:index])
            )
            self._raise_error(f"Duplicate associated type binding '{duplicate}'", node)
        args = tuple(self._type_from_ast(child) for child in node.children if child.type != ASTType.NAMED_ARGUMENT)
        positional_nodes = tuple(child for child in node.children if child.type != ASTType.NAMED_ARGUMENT)
        if name == "array":
            if len(node.children) != 2:
                self._raise_error("Array type expects an element type and compile-time length", node)
            element = self._type_from_ast(node.children[0])
            self._reject_complex_collection_element(element, node)
            length = self._constant_integer(node.children[1])
            if length is None or length < 0 or length > 9223372036854775807:
                self._raise_error("Array length must be a non-negative compile-time integer", node)
            return ArrayType(element, length)
        if name in {"list", "set"} and len(args) == 1:
            self._reject_complex_collection_element(args[0], node)
            return CollectionType(name, args[0])
        if name == "map" and len(args) == 2:
            self._reject_complex_collection_element(args[0], node)
            self._reject_complex_collection_element(args[1], node)
            self._validate_hashable_key(args[0], node)
            return MapType(args[0], args[1])
        if name == "tuple":
            if len(args) == 2 and args[1] == ELLIPSIS:
                return TupleType((args[0],), variadic=True)
            if any(argument == ELLIPSIS for argument in args):
                self._raise_error("Tuple ellipsis must be the final type argument", node)
            return TupleType(args, variadic=False)
        if name == "option" and len(args) == 1:
            return OptionType(args[0])
        if name == "range" and len(args) == 1:
            if args[0] not in {BYTE, INT8, INT32, INT64}:
                self._raise_error("Range values require integer bounds", node)
            return RangeType(args[0])
        if name == "result" and len(args) == 2:
            return ResultType(args[0], args[1])
        if name == "iterator" and len(args) == 1:
            return IteratorType(args[0])
        if name == "entry" and len(args) == 2:
            return EntryType(args[0], args[1])
        if name == "union":
            self._reject_none_union_member(UnionType(args), node)
            return UnionType(args)
        if name == "callable" and len(args) >= 1:
            self._validate_effect_names(node, tuple(node.metadata.get("effects", ())))
            return FunctionType(
                "callable", args[:-1], args[-1], effects=self._canonical_effects(node.metadata.get("effects", ()))
            )
        symbol = self.current_scope.lookup(str(value))
        if isinstance(symbol, RecordSymbol):
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node)
            for argument, argument_node in zip(args, positional_nodes, strict=True):
                if isinstance(argument, UnknownType) and argument_node.type == ASTType.IDENTIFIER:
                    self._raise_error(f"Unknown type '{argument_node.value}'", argument_node)
            self._validate_type_parameter_bounds(symbol, dict(zip(symbol.type_parameters, args, strict=True)), node)
            result = GenericType(symbol.type, args)
            self._validate_record_application_type(result, node)
            return result
        if isinstance(symbol, ClassSymbol) and symbol.type_parameters:
            if named_associated:
                self._raise_error(f"Generic class '{symbol.name}' does not accept associated type bindings", node)
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node)
            for argument, argument_node in zip(args, positional_nodes, strict=True):
                if isinstance(argument, UnknownType) and argument_node.type == ASTType.IDENTIFIER:
                    self._raise_error(f"Unknown type '{argument_node.value}'", argument_node)
            bindings = dict(zip(symbol.type_parameters, args, strict=True))
            self._validate_type_parameter_bounds(symbol, bindings, node)
            result = GenericType(symbol.type, args, named_associated)
            if not self._contains_type_parameter(result) and not self._contains_unknown(result):
                self._deferred_generic_class_annotations.setdefault((id(symbol), args), (symbol, bindings, node))
            return result
        if isinstance(symbol, ProtocolSymbol):
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node)
            for argument, argument_node in zip(
                args, (child for child in node.children if child.type != ASTType.NAMED_ARGUMENT), strict=True
            ):
                if isinstance(argument, UnknownType) and argument_node.type == ASTType.IDENTIFIER:
                    self._raise_error(f"Unknown type '{argument_node.value}'", argument_node)
            self._validate_type_parameter_bounds(symbol, dict(zip(symbol.type_parameters, args, strict=True)), node)
            invalid = [name for name, _ in named_associated if name not in symbol.associated_types]
            if invalid:
                self._raise_error(f"Unknown associated type '{invalid[0]}' on protocol '{symbol.name}'", node)
            for name, argument in named_associated:
                if isinstance(argument, UnknownType):
                    self._raise_error(f"Unknown type for associated binding '{name}'", node)
            canonical_bindings = tuple(
                (name, value)
                for name in symbol.associated_types
                for binding_name, value in named_associated
                if binding_name == name
            )
            return GenericType(symbol.type, args, canonical_bindings)
        if symbol is not None:
            self._raise_error(f"'{value}' is not a generic type", node)
        self._raise_error(f"Unknown generic type '{value}'", node)
        return UnknownType(f"unknown generic type: {value}")

    def _protocol_self_type_in(self, semantic_type: SemanticType) -> SemanticType | None:
        if isinstance(semantic_type, TypeParameterType) and semantic_type.name == "Self":
            return semantic_type
        for attribute in ("parameters", "returns", "inner", "success", "error", "element", "key", "value"):
            nested = getattr(semantic_type, attribute, None)
            if isinstance(nested, SemanticType):
                found = self._protocol_self_type_in(nested)
                if found is not None:
                    return found
        for attribute in ("members", "elements", "arguments"):
            nested = getattr(semantic_type, attribute, ())
            if any(isinstance(item, SemanticType) and self._protocol_self_type_in(item) for item in nested):
                return TypeParameterType("Self")
        return None

    def _protocol_self_type_text(self, semantic_type: SemanticType) -> str:
        if isinstance(semantic_type, FunctionType):
            parameters = ", ".join(self._protocol_self_type_text(item) for item in semantic_type.parameters)
            return_type = self._protocol_self_type_text(semantic_type.returns)
            return f"Callable[{parameters}, {return_type}]"
        return str(semantic_type)

    def _validate_protocol_self_type(
        self,
        protocol_name: str,
        member_kind: str,
        member_name: str,
        semantic_type: SemanticType,
        allow_option: bool = False,
        allow_direct_self: bool = True,
        node: ASTNode | None = None,
    ) -> None:
        if isinstance(semantic_type, TypeParameterType) and allow_direct_self:
            return
        if (
            allow_option
            and isinstance(semantic_type, OptionType)
            and isinstance(semantic_type.inner, TypeParameterType)
        ):
            return
        if self._protocol_self_type_in(semantic_type) is not None:
            self._raise_error(
                f"Protocol '{protocol_name}' {member_kind} '{member_name}' uses unsupported nested Self type "
                f"'{self._protocol_self_type_text(semantic_type)}'",
                node,
            )

    def _validate_protocol_method_self_types(
        self, protocol_name: str, method_name: str, signature: FunctionType, node: ASTNode | None = None
    ) -> None:
        if not signature.parameter_names or signature.parameter_names[0] != "self":
            self._raise_error(
                f"Protocol method '{method_name}' must declare 'self' as its first parameter",
                node,
            )
        for parameter in signature.parameters[1:]:
            self._validate_protocol_self_type(protocol_name, "method", method_name, parameter, node=node)
        self._validate_protocol_self_type(
            protocol_name, "method", method_name, signature.returns, allow_option=True, node=node
        )

    def _is_assignable(self, target: SemanticType, value: SemanticType, node: ASTNode | None = None) -> bool:
        if isinstance(target, MapType):
            self._validate_hashable_key(target.key, node)
        if isinstance(value, TypeParameterType) and (
            isinstance(target, ProtocolType)
            or isinstance(target, GenericType)
            and isinstance(target.base, ProtocolType)
        ):
            if target == self._type_parameter_bound_type(value.name):
                return True
        if (
            target == value
            and not isinstance(
                target,
                (
                    FunctionType,
                    GenericType,
                    CollectionType,
                    ArrayType,
                    MapType,
                    OptionType,
                    ResultType,
                    TupleType,
                    UnionType,
                ),
            )
            and not isinstance(value, FunctionType)
        ):
            return True
        if isinstance(target, GenericType) and isinstance(target.base, ClassType):
            actual = value.base if isinstance(value, GenericType) else value
            if isinstance(actual, ClassType):
                class_symbol = self.current_scope.lookup(actual.name) or self._lookup_symbol_by_codegen_name(
                    actual.name
                )
                target_symbol = self.current_scope.lookup(target.base.name) or self._lookup_symbol_by_codegen_name(
                    target.base.name
                )
                target_name = target_symbol.name if isinstance(target_symbol, ClassSymbol) else target.base.name
                if isinstance(class_symbol, ClassSymbol) and target_name in class_symbol.mro:
                    bindings = self._base_type_bindings(
                        class_symbol, target_name, value if isinstance(value, GenericType) else actual
                    )
                    actual_arguments = tuple(bindings[name] for name in getattr(target_symbol, "type_parameters", ()))
                    return len(actual_arguments) == len(target.arguments) and all(
                        same_type_argument(expected, actual_argument)
                        for expected, actual_argument in zip(target.arguments, actual_arguments, strict=True)
                    )
                if isinstance(value, GenericType) and (
                    actual.name == target.base.name
                    or isinstance(target_symbol, ClassSymbol)
                    and actual.name == target_symbol.type.name
                ):
                    return len(target.arguments) == len(value.arguments) and all(
                        same_type_argument(expected, actual_argument)
                        for expected, actual_argument in zip(target.arguments, value.arguments, strict=True)
                    )
        if isinstance(target, ClassType) and isinstance(value, ClassType):
            actual = self.current_scope.lookup(value.name) or self._lookup_symbol_by_codegen_name(value.name)
            expected = self.current_scope.lookup(target.name) or self._lookup_symbol_by_codegen_name(target.name)
            if isinstance(actual, ClassSymbol) and isinstance(expected, ClassSymbol):
                return any(
                    base is expected or expected.codegen_name is not None and base.codegen_name == expected.codegen_name
                    for name in actual.mro[1:]
                    if (base := actual.base_symbols.get(name) or self.current_scope.lookup(name)) is not None
                )
        if isinstance(target, ProtocolType):
            self._validate_protocol_conformance(target, value, node)
            return True
        if isinstance(target, GenericType) and isinstance(target.base, ProtocolType):
            if target == value:
                return True
            self._validate_protocol_conformance(
                target.base, value, node, target.arguments, dict(target.associated_bindings)
            )
            return True
        if isinstance(target, CollectionType) and isinstance(value, CollectionType):
            return target.name.split("[", 1)[0] == value.name.split("[", 1)[0] and self._is_assignable(
                target.element, value.element, node
            )
        if isinstance(target, ArrayType) and isinstance(value, ArrayType):
            return target.length == value.length and self._is_assignable(target.element, value.element, node)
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
            if target.variadic:
                element = target.elements[0]
                if value.variadic:
                    return self._is_assignable(element, value.elements[0], node)
                return bool(value.elements) and all(
                    self._is_assignable(element, actual, node) for actual in value.elements
                )
            return (
                not value.variadic
                and len(target.elements) == len(value.elements)
                and all(
                    self._is_assignable(expected, actual, node)
                    for expected, actual in zip(target.elements, value.elements, strict=True)
                )
            )
        if isinstance(target, UnionType) and isinstance(value, UnionType):
            for variant in value.members:
                for member in target.members:
                    try:
                        if self._is_assignable(member, variant, node):
                            break
                    except SemanticError:
                        continue
                else:
                    return False
            return True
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

    def _validate_hashable_key(self, semantic_type: SemanticType, node: ASTNode | None = None) -> None:
        if isinstance(semantic_type, (JunctionType, UnionType)):
            for member in semantic_type.members:
                self._validate_hashable_key(member, node)
            return
        if isinstance(semantic_type, (CollectionType, MapType, IteratorType)):
            self._raise_error(f"Map key type '{semantic_type}' is not hashable", node)
        if isinstance(semantic_type, ArrayType):
            self._validate_hashable_key(semantic_type.element, node)
        elif isinstance(semantic_type, OptionType):
            self._validate_hashable_key(semantic_type.inner, node)
        elif isinstance(semantic_type, ResultType):
            self._validate_hashable_key(semantic_type.success, node)
            self._validate_hashable_key(semantic_type.error, node)
        elif isinstance(semantic_type, TupleType):
            for element in semantic_type.elements:
                self._validate_hashable_key(element, node)
        elif isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            record_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
            symbol = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
                record_type.name
            )
            bindings = (
                dict(zip(symbol.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            for field in getattr(symbol, "fields", {}).values():
                self._validate_hashable_key(self._substitute_type(field.type, bindings), node)

    def _validate_protocol_conformance(
        self,
        protocol_type: ProtocolType,
        value_type: SemanticType,
        node: ASTNode | None,
        protocol_arguments: tuple[SemanticType, ...] = (),
        associated_bindings: dict[str, SemanticType] | None = None,
        *,
        error_code: str = "E0305",
    ) -> None:
        actual_type = value_type.base if isinstance(value_type, GenericType) else value_type
        if isinstance(actual_type, RecordType):
            self._validate_record_protocol_conformance(
                protocol_type,
                value_type,
                node,
                protocol_arguments,
                associated_bindings or {},
                error_code=error_code,
            )
            return
        if not isinstance(actual_type, ClassType):
            self._raise_error(
                f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'",
                node,
                code=error_code,
                help=f"Provide a type that satisfies protocol '{protocol_type.name}'",
            )
        class_symbol = self.current_scope.lookup(actual_type.name) or self._lookup_symbol_by_codegen_name(
            actual_type.name
        )
        protocol_symbol = self.current_scope.lookup(protocol_type.name) or self._lookup_symbol_by_codegen_name(
            protocol_type.name
        )
        if not isinstance(class_symbol, ClassSymbol) or not isinstance(protocol_symbol, ProtocolSymbol):
            self._raise_error(
                f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'",
                node,
                code=error_code,
                help=f"Provide a type that satisfies protocol '{protocol_type.name}'",
            )
        bindings = dict(zip(protocol_symbol.type_parameters, protocol_arguments, strict=True))
        if associated_bindings:
            bindings.update(associated_bindings)
        bindings["Self"] = (
            value_type
            if isinstance(value_type, GenericType)
            else (
                GenericType(
                    class_symbol.type,
                    tuple(TypeParameterType(name) for name in class_symbol.type_parameters),
                )
                if class_symbol.type_parameters
                else class_symbol.type
            )
        )
        inferred_bindings: dict[str, SemanticType] = {}
        if protocol_symbol.associated_types and not associated_bindings:
            self._infer_implemented_associated_types(
                protocol_symbol, class_symbol, node, inferred_bindings, error_code=error_code
            )
            bindings.update(inferred_bindings)
        concrete_bindings = dict(bindings)
        if isinstance(value_type, GenericType):
            class_bindings = dict(zip(getattr(class_symbol, "type_parameters", ()), value_type.arguments, strict=True))
            concrete_bindings = {
                name: self._substitute_type(value, class_bindings) for name, value in concrete_bindings.items()
            }
        missing = [name for name in protocol_symbol.associated_types if name not in concrete_bindings]
        if missing:
            self._raise_error(
                f"Protocol '{protocol_type.name}' requires explicit associated type binding '{missing[0]}'",
                node,
                code=error_code,
            )
        implementation_bindings = {
            name: inferred_bindings.get(name, value)
            for name in protocol_symbol.associated_types
            if (value := concrete_bindings.get(name)) is not None
        }
        implementation = (
            GenericType(protocol_symbol.type, protocol_arguments, tuple(implementation_bindings.items()))
            if protocol_arguments or implementation_bindings
            else protocol_symbol.type
        )
        existing = class_symbol.protocol_implementations.get(protocol_symbol.name)
        if existing is not None and not isinstance(value_type, GenericType) and existing != implementation:
            self._raise_error(
                f"Class '{class_symbol.name}' has conflicting associated type bindings for protocol "
                f"'{protocol_symbol.name}'",
                node,
                code=error_code,
            )
        for name, field in protocol_symbol.attributes.items():
            actual = next(
                (
                    owner.attributes[name]
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(
                        owner := (
                            class_symbol
                            if owner_name == class_symbol.name
                            else self.current_scope.lookup(owner_name) or class_symbol.base_symbols.get(owner_name)
                        ),
                        ClassSymbol,
                    )
                    and name in owner.attributes
                ),
                None,
            )
            if actual is None:
                self._raise_error(
                    f"Protocol '{protocol_type.name}' requires field '{name}'",
                    node,
                    code=error_code,
                )
            owner_name = next(
                (
                    owner_name
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(
                        owner := (
                            class_symbol
                            if owner_name == class_symbol.name
                            else self.current_scope.lookup(owner_name) or class_symbol.base_symbols.get(owner_name)
                        ),
                        ClassSymbol,
                    )
                    and name in owner.attributes
                ),
                class_symbol.name,
            )
            actual_type = self._substitute_type(
                actual.type, self._base_type_bindings(class_symbol, owner_name, value_type)
            )
            if not self._protocol_types_match(field.type, actual_type, concrete_bindings):
                self._raise_error(
                    f"Protocol '{protocol_type.name}' field '{name}' has incompatible type", node, code=error_code
                )
            if field.is_mutable and not actual.is_mutable:
                self._raise_error(
                    f"Protocol '{protocol_type.name}' field '{name}' must be mutable", node, code=error_code
                )
        for name, method in protocol_symbol.methods.items():
            actual = next(
                (
                    owner.methods[name]
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(
                        owner := (
                            class_symbol
                            if owner_name == class_symbol.name
                            else self.current_scope.lookup(owner_name) or class_symbol.base_symbols.get(owner_name)
                        ),
                        ClassSymbol,
                    )
                    and name in owner.methods
                ),
                None,
            )
            if actual is None:
                self._raise_error(f"Protocol '{protocol_type.name}' requires method '{name}'", node, code=error_code)
            expected = self._substitute_protocol_type(method.type, concrete_bindings)
            owner_name = next(
                (
                    owner_name
                    for owner_name in (class_symbol.name,) + class_symbol.mro[1:]
                    if isinstance(
                        owner := (
                            class_symbol
                            if owner_name == class_symbol.name
                            else self.current_scope.lookup(owner_name) or class_symbol.base_symbols.get(owner_name)
                        ),
                        ClassSymbol,
                    )
                    and name in owner.methods
                ),
                class_symbol.name,
            )
            actual_signature = self._substitute_type(
                actual.type, self._base_type_bindings(class_symbol, owner_name, value_type)
            )
            if actual.declaration is not None and actual.declaration.value.fn.params:
                params = list(actual_signature.parameters)
                if actual.declaration.value.fn.params[0].name == "self":
                    params[0] = value_type if isinstance(value_type, GenericType) else class_symbol.type
                actual_signature = FunctionType(
                    actual_signature.name,
                    tuple(params),
                    actual_signature.returns,
                    actual_signature.parameter_names,
                    actual_signature.defaults,
                    actual_signature.effects,
                )
            if not actual_signature.effects <= expected.effects:
                self._raise_error(
                    f"Protocol '{protocol_type.name}' method '{name}' adds effects",
                    node,
                    code=error_code,
                )
            if not self._protocol_types_match(expected, actual_signature, bindings, compare_effects=False):
                self._raise_error(
                    f"Protocol '{protocol_type.name}' method '{name}' has incompatible signature",
                    node,
                    code=error_code,
                )
        if not isinstance(value_type, GenericType) or existing is None:
            class_symbol.protocol_implementations[protocol_symbol.name] = implementation
        if isinstance(value_type, GenericType):
            class_symbol.protocol_specializations.setdefault(protocol_symbol.name, {})[value_type.arguments] = (
                GenericType(
                    protocol_symbol.type,
                    protocol_arguments,
                    tuple((name, concrete_bindings[name]) for name in protocol_symbol.associated_types),
                )
            )

    def _validate_record_protocol_conformance(
        self,
        protocol_type: ProtocolType,
        value_type: SemanticType,
        node: ASTNode | None,
        protocol_arguments: tuple[SemanticType, ...],
        associated_bindings: dict[str, SemanticType],
        *,
        error_code: str,
    ) -> None:
        record_type = value_type.base if isinstance(value_type, GenericType) else value_type
        record_symbol = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
            record_type.name
        )
        protocol_symbol = self.current_scope.lookup(protocol_type.name) or self._lookup_symbol_by_codegen_name(
            protocol_type.name
        )
        if not isinstance(record_symbol, RecordSymbol) or not isinstance(protocol_symbol, ProtocolSymbol):
            self._raise_error(
                f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'",
                node,
                code=error_code,
                help=f"Provide a type that satisfies protocol '{protocol_type.name}'",
            )
        if protocol_symbol.methods:
            self._raise_error(
                f"Record '{record_type.name}' cannot conform to protocol '{protocol_type.name}' with methods",
                node,
                code=error_code,
            )
        bindings = dict(zip(protocol_symbol.type_parameters, protocol_arguments, strict=True))
        bindings.update(associated_bindings)
        if isinstance(value_type, GenericType):
            bindings.update(dict(zip(record_symbol.type_parameters, value_type.arguments, strict=True)))
        inferred: dict[str, SemanticType] = {}
        for name, requirement in protocol_symbol.attributes.items():
            actual = record_symbol.fields.get(name)
            if actual is None:
                self._raise_error(f"Protocol '{protocol_type.name}' requires field '{name}'", node, code=error_code)
            self._infer_type_arguments(
                requirement.type,
                self._substitute_type(actual.type, bindings),
                inferred,
                node,
                error_code=error_code,
            )
        bindings.update(inferred)
        missing = [name for name in protocol_symbol.associated_types if name not in bindings]
        if missing:
            self._raise_error(
                f"Protocol '{protocol_type.name}' requires explicit associated type binding '{missing[0]}'",
                node,
                code=error_code,
            )
        for name, requirement in protocol_symbol.attributes.items():
            actual = record_symbol.fields[name]
            if not self._protocol_types_match(requirement.type, self._substitute_type(actual.type, bindings), bindings):
                self._raise_error(
                    f"Protocol '{protocol_type.name}' field '{name}' has incompatible type", node, code=error_code
                )
        implementation_bindings = {
            name: bindings[name] for name in protocol_symbol.associated_types if name in bindings
        }
        implementation = (
            GenericType(protocol_symbol.type, protocol_arguments, tuple(implementation_bindings.items()))
            if protocol_arguments or implementation_bindings
            else protocol_symbol.type
        )
        record_symbol.protocol_implementations[protocol_symbol.name] = implementation
        if isinstance(value_type, GenericType):
            record_symbol.protocol_specializations.setdefault(protocol_symbol.name, {})[value_type.arguments] = (
                implementation
            )

    def _substitute_protocol_type(self, semantic_type: SemanticType, bindings: dict[str, SemanticType]) -> SemanticType:
        return self._substitute_type(semantic_type, bindings)

    def _protocol_types_match(
        self,
        expected: SemanticType,
        actual: SemanticType,
        bindings: dict[str, SemanticType],
        *,
        compare_effects: bool = True,
    ) -> bool:
        expected = self._substitute_protocol_type(expected, bindings)
        if isinstance(expected, FunctionType) and isinstance(actual, FunctionType):
            return (
                (not compare_effects or expected.effects == actual.effects)
                and len(expected.parameters) == len(actual.parameters)
                and all(
                    self._protocol_types_match(expected_parameter, actual_parameter, bindings)
                    for expected_parameter, actual_parameter in zip(expected.parameters, actual.parameters, strict=True)
                )
                and self._protocol_types_match(expected.returns, actual.returns, bindings)
            )
        if isinstance(expected, GenericType) and isinstance(actual, ClassType) and expected.base == actual:
            return True
        if expected == actual:
            return True
        if isinstance(expected, TypeParameterType) and expected.name == "Self":
            return isinstance(actual, (ClassType, GenericType))
        if isinstance(expected, ProtocolType) or (
            isinstance(expected, GenericType) and isinstance(expected.base, ProtocolType)
        ):
            try:
                return self._is_assignable(expected, actual)
            except SemanticError:
                return False
        return can_assign(expected, actual) and can_assign(actual, expected)

    def _selects_generic_class(self, kind: object) -> bool:
        """Report whether a declared type names a generic class specialization."""
        if isinstance(kind, GenericType):
            return isinstance(kind.base, ClassType)
        nested = [getattr(kind, name, None) for name in ("inner", "success", "error", "element", "key", "value")]
        return any(
            self._selects_generic_class(item)
            for item in (*nested, *getattr(kind, "elements", ()))
            if isinstance(item, SemanticType)
        )

    def _visit_declared(self, node: ASTNode, kind: SemanticType | None) -> Any:
        """Visit a value whose declared type may select the generic class it constructs."""
        self._declare_wide_literal(node, kind)
        return self._visit_expecting(node, kind) if self._selects_generic_class(kind) else self._safe_visit(node)

    def _visit_expecting(self, node: ASTNode, kind: SemanticType | None) -> Any:
        """Visit a value with its declared type as the expected one."""
        self._declare_wide_literal(node, kind)
        previous = self._expected_expression_type
        self._expected_expression_type = kind
        try:
            return self._safe_visit(node)
        finally:
            self._expected_expression_type = previous

    def _safe_visit(self, node: ASTNode) -> Any:
        try:
            return self.visit(node)
        except SemanticError as error:
            self._record_semantic_error(node, error)
            return node

    def _record_semantic_error(self, node: ASTNode, error: SemanticError) -> None:
        self.diagnostics.append(error)
        self._error_nodes.add(id(node))
        self._record_type(node, UnknownType(error.message))

    def _enter_scope(self) -> SymbolTable:
        self.current_scope = self.current_scope.child()
        self.scopes.append(self.current_scope)
        return self.current_scope

    def _reject_captured_assignment(self, name: str, node: ASTNode) -> None:
        """A function captures by value, so an assignment would change only its copy."""
        if self.current_scope.captures(name):
            self._raise_error(f"Cannot assign to captured variable '{name}'", node)

    def _leave_scope(self, previous_scope: SymbolTable) -> None:
        self.current_scope = previous_scope

    def _set_compile_time_integer(self, symbol: VariableSymbol, value: int | None) -> None:
        original = symbol.compile_time_integer
        if original == value:
            return
        if self._function_integer_snapshot is not None:
            scope, writes = self._function_integer_snapshot
            identity = id(symbol)
            if identity not in writes and scope.contains_variable(symbol):
                writes[identity] = (symbol, original)
        symbol.compile_time_integer = value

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
        for node in record_dependency_order(self._ast.get("body", [])):
            self._safe_visit(node)
        constructed = {
            (id(symbol), tuple(bindings.values())) for symbol, bindings, _ in self._deferred_generic_class_checks
        }
        annotation_checks = (
            request for key, request in self._deferred_generic_class_annotations.items() if key not in constructed
        )
        for symbol, bindings, call_node in (*self._deferred_generic_class_checks, *annotation_checks):
            try:
                self._validate_specialized_generic_class(symbol, bindings, call_node)
            except SemanticError as error:
                self.diagnostics.append(error)
        for declaration, bindings, call_node in self._deferred_generic_collection_checks:
            try:
                self._validate_specialized_generic_body(declaration, bindings, call_node)
            except SemanticError as error:
                self.diagnostics.append(error)
        return self._finish()


__all__ = ["ANNOTATION_TYPES", "AnalyzerBase", "LITERAL_TYPES", "NodeVisitor"]
