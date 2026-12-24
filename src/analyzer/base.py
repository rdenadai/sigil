"""Shared semantic-analyzer context, visitor dispatch, and recovery."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Callable, NoReturn

from src.analyzer.contracts.names import shown
from src.analyzer.records import record_dependency_order
from src.analyzer.result import AnalysisResult
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ModuleSymbol,
    RecordSymbol,
    Symbol,
    SymbolTable,
    VariableSymbol,
)
from src.analyzer.types import (
    BOOL,
    ArrayType,
    BYTE,
    CALLABLE,
    CHAR,
    COMPLEX,
    ELLIPSIS,
    FLOAT32,
    FLOAT64,
    INT32,
    NONE,
    OBJECT,
    STRING,
    SemanticType,
    CollectionType,
    EnumType,
    ClassType,
    FunctionType,
    GenericType,
    MapType,
    MatrixType,
    TupleType,
    OptionType,
    ResultType,
    RecordType,
    UnionType,
    UnknownType,
    TypeParameterType,
)
from src.analyzer.type_system import (
    ANNOTATION_TYPES,
    AssignabilityMixin,
    ProtocolBoundMixin,
    ProtocolConformanceMixin,
    RowTypeMixin,
    TypeResolutionMixin,
)
from src.analyzer.float_range import fits_float
from src.analyzer.matrix.elements import matrix_element_context, matrix_element_problem
from src.analyzer.matrix.methods import converts_to_expected
from src.analyzer.refinements.types import UncheckedLiteral
from src.analyzer.schema import FollowOnError, SemanticError, SemanticExceptionGroup, TypeMismatchError
from src.analyzer.type_parts import too_deep_to_specialize
from src.analyzer.type_system.resolution import TypeParameterScope
from src.parser.schema import ASTNode, ASTType


INSTANCE_MARK = "\x1f"  # Before the number of a call, in the name of a type parameter that the call infers.
_CALL_INSTANCE = re.compile(rf"{INSTANCE_MARK}\d+")
COLLECTION_LITERALS = {
    ASTType.LIST_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.MAP_LITERAL,
    ASTType.ARRAY_LITERAL,
    ASTType.MATRIX_LITERAL,
}
# Their value is one of several expressions, which may be literals.
JOINED_VALUES = {ASTType.TERNARY_EXPRESSION, ASTType.COALESCE_EXPRESSION, ASTType.MATCH_EXPRESSION}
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
        if "unsafe" in node.metadata:
            return self._visit_unsafe(node)  # type: ignore[attr-defined]
        node_name = node.type.value if isinstance(node.type, ASTType) else str(node.type)
        visitor: Callable[[ASTNode], Any] = getattr(self, f"_visit_{node_name}", self.generic_visit)
        return visitor(node)

    def generic_visit(self, node: ASTNode) -> Any:
        self._raise_error(f"No semantic visitor for {node.type}", node, code="E0381")


class AnalyzerBase(
    TypeResolutionMixin,
    AssignabilityMixin,
    ProtocolBoundMixin,
    ProtocolConformanceMixin,
    RowTypeMixin,
    NodeVisitor,
):
    """State shared by the analyzer's expression and statement mixins."""

    if TYPE_CHECKING:

        def _declare_protocols(self, body: list[ASTNode]) -> None: ...

        def _declare_classes(self, body: list[ASTNode]) -> None: ...

        def _effect_facts(self) -> dict[tuple, frozenset[str]]: ...

        def _convert_storage(self, node: ASTNode, target: SemanticType, *, element: bool = False) -> None: ...

        def _declare_wide_literal(self, node: ASTNode, kind: SemanticType | None) -> None: ...

        def _widen_literals(self, node: ASTNode, target: SemanticType) -> bool: ...

        def _restore_converted_operand(self, node: ASTNode) -> None: ...

    def __init__(self, ast: dict[str, Any]) -> None:
        """Initialize shared semantic-analysis state."""
        self._ast = ast
        self.current_scope = SymbolTable()
        self.scopes: list[SymbolTable] = []
        self.node_types: dict[int, SemanticType] = {}
        # node_types is keyed by id(): keep each typed node alive, so a temporary node's id is never reused.
        self._typed_nodes: dict[int, ASTNode] = {}
        # The answers of `_contains_unknown` by identity, with the type that keeps each identity in use.
        self._unknown_types: dict[int, tuple[SemanticType, bool]] = {}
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
        # The source name of each local that a try, catch or finally block renamed.
        self._call_instances = 0
        self._renamed_locals: dict[str, str] = {}
        self._checking_assignment_target = False
        self._field_target_count = 0
        self._loop_depth = 0
        self._class_stack: list[Any] = []
        self._local_generic_functions: dict[int, ASTNode] = {}  # By id(), with their decorators.
        # Each field that the module assigns, and the global name of each module variable that a function assigns.
        self._replaced_names: set[str] = set()
        self._has_local_defaults = False  # Whether a function declared in a body has a default.
        self._error_nodes: set[int] = set()
        self.modules: dict[str, Any] = {}
        self._predeclared_imports: set[int] = set()
        self._type_parameters: list[TypeParameterScope] = []
        self._expected_expression_type: SemanticType | None = None
        # `Ok` and `Err` calls visited without a type for the variant they do not hold; a later visit may give it.
        self._open_results: list[ASTNode] = []
        self._empty_literals: list[ASTNode] = []
        self._option_inference_nodes: dict[int, set[int]] = {}
        # Declarations whose only value so far is None, by symbol id; an assignment gives them a type.
        self.open_option_declarations: dict[int, ASTNode] = {}
        self._protocol_self_type: SemanticType | None = None
        self._protocol_associated_types: tuple[str, ...] = ()
        self._top_level_compile_time_values: dict[str, int] = {}
        self._signature_constants: dict[str, int] | None = None
        # Set while the parameters of an extern import resolve: only they may have a cfn[...] type.
        self._c_callback_parameter = False
        self._c_callbacks: dict[int, tuple[ASTNode, FunctionSymbol]] = {}
        # How many `unsafe:` blocks enclose the statement being analyzed.
        self._unsafe_depth = 0
        self._contract_entries: list[ASTNode] = []
        self._finite_copies: set[SemanticType] = set()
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
        # Per method declaration: the effects of its body and of its defaults, inferred before any body is analyzed.
        self._method_effects: dict[int, tuple[frozenset[str], tuple[frozenset[str], ...]]] = {}
        # Methods whose signature is settled before their class is visited, by id().
        self._declared_methods: set[int] = set()
        self._declared_protocols: set[int] = set()
        # Bounds that the declarations name, and the type parameters in scope there.
        self._deferred_bound_checks: list[tuple[Callable[[], None], list[TypeParameterScope]]] = []
        self._protocols_declared = False
        self._members_declared = False
        # The effects of the signatures before the first body, and those that an earlier analysis found in the bodies.
        self._assumed_effects: dict[tuple, frozenset[str]] | None = None
        self._known_effects: dict[tuple, frozenset[str]] = {}
        # The method that each member call reaches, by the id() of the call, for the prepass of the next analysis.
        self._called_methods: dict[int, Any] = {}
        # What the check of `pure` and `& {}` verifies after every module is analyzed; see src/analyzer/purity.
        self._pure_functions: list[Any] = []
        self._pure_values: list[Any] = []
        self._pure_targets: list[Any] = []
        self._pure_witnesses: list[Any] = []
        self._declares_pure_methods = False
        # The outermost functions with a `linear` or `affine` variable, by id().
        self._owning_bodies: dict[int, ASTNode] = {}
        self._collecting_default_effects = False
        self._collecting_initializer_effects = False
        self._in_finally = False
        self._finally_catch_depth = 0
        # Per function or lambda body: its generator element type, None, or a lambda marker.
        self._yield_contexts: list[Any] = []
        self._uses_generators = False
        # Protocols without `to_string` whose values the module shows as text. Their witnesses have to give it.
        self._shown_protocols: set[str] = set()
        self._comparable_types: set[SemanticType] = set()
        self._derived_checks: set[tuple[SemanticType, str]] = set()
        # A derived method uses the fields of a base class of another module, and any type argument.
        self._writing_derived = False
        self._class_keys: dict[SemanticType, tuple[ClassSymbol, ASTNode | None, str]] = {}
        # Whether a generic body shows a value whose type its specialization gives, so any protocol can be shown.
        self._shows_type_parameters = False
        # One entry per function, lambda, or test body: True while it is async.
        self._async_contexts: list[bool] = []
        # Handle expressions around the current point of the innermost function body.
        self._handle_depth = 0
        self._uses_async = False
        # Literals that do not fit in every floating type; an operand visited later can still give them a wider one.
        self._large_literals: list[ASTNode] = []
        # Names whose declaration failed, by symbol id.
        self._failed_symbols: dict[int, VariableSymbol] = {}
        self.unchecked_literals: list[UncheckedLiteral] = []
        # Pipe stages, by node id, that the stage after them already analyzed as its piped value.
        self._analyzed_pipes: set[int] = set()
        self._pending_callable_default_checks: list[tuple[ASTNode, VariableSymbol]] = []
        self._queued_callable_default_checks: set[int] = set()
        self._reported_callable_default_checks: set[int] = set()

    def _raise_error(
        self,
        message: str,
        node: ASTNode | None,
        error_class: type[SemanticError] = SemanticError,
        *,
        code: str,
        note: str | None = None,
        help: str | None = None,
    ) -> NoReturn:
        token = node.token if node else None
        if INSTANCE_MARK in f"{message}{note}{help}":
            message = _CALL_INSTANCE.sub("", message)
            note, help = (text and _CALL_INSTANCE.sub("", text) for text in (note, help))
        for unique, name in self._renamed_locals.items():
            message = message.replace(unique, name)
            note, help = (text and text.replace(unique, name) for text in (note, help))
        raise error_class(
            shown(message),
            line=token.line if token else None,
            column=token.column if token else None,
            code=code,
            note=note and shown(note),
            help=help and shown(help),
            end_line=token.line if token and token.end_column is not None else None,
            end_column=token.end_column if token else None,
        )

    def _require_known(self, semantic_type: SemanticType) -> None:
        """Stop when a value has no type because of an error that is already reported."""
        if isinstance(semantic_type, UnknownType) and self.diagnostics:
            raise FollowOnError("The value has an error of its own")

    def _require_known_parts(self, node: ASTNode, name: str | None = None) -> None:
        """Stop when an error already reported, or an empty literal, leaves a value or a part of it without a type."""
        pending = [node]
        while pending:
            part = pending.pop()
            if id(part) in self.node_types:
                self._require_known(self.node_types[id(part)])
            pending.extend(part.children)
        self._reject_open_literal(node, name)  # type: ignore[attr-defined]

    def _require_declared(self, node: ASTNode) -> None:
        """Stop when an expression reads a name whose declaration failed, so its value is not known."""
        pending = [node]
        while pending:
            part = pending.pop()
            symbol = self.current_scope.lookup(part.value) if part.type == ASTType.IDENTIFIER else None
            if isinstance(symbol, VariableSymbol):
                self._require_known(symbol.type)
                if id(symbol) in self._failed_symbols:
                    raise FollowOnError("The declaration has an error of its own")
            pending.extend(part.children)

    def _declare_failed(self, name: str, semantic_type: SemanticType, *, is_mutable: bool) -> None:
        """Declare a name whose declaration failed, so that its uses do not report the name as undefined."""
        if self.current_scope.contains_local(name):
            existing = self.current_scope.lookup(name)
            if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                return
        if name != "_":
            symbol = VariableSymbol(
                name, semantic_type, is_mutable=is_mutable, is_const=not is_mutable, is_initialized=True
            )
            self.current_scope.define(name, symbol)
            self._failed_symbols[id(symbol)] = symbol

    def _check_when_declared(self, check: Callable[[], None]) -> None:
        """Run a conformance check now, or once every protocol, class and record has its members."""
        if self._members_declared:
            check()
        else:
            self._deferred_bound_checks.append((check, self._type_parameters.copy()))

    def _record_type(self, node: ASTNode, semantic_type: SemanticType) -> SemanticType:
        return self._record_copied_type(node, semantic_type)

    def _record_copied_type(self, node: ASTNode, semantic_type: SemanticType) -> SemanticType:
        """Record a type without the checks of `_record_type`, for a type copied from an analyzed node."""
        self.node_types[id(node)] = semantic_type
        self._typed_nodes[id(node)] = node
        return semantic_type

    def _node_type(self, node: ASTNode) -> SemanticType:
        """Return the type of an expression for an operation, which reads a refined value as one of its base type."""
        kind = self.node_types.get(id(node)) or UnknownType("untyped expression")
        return kind.wide or kind

    def _value_type(self, node: ASTNode) -> SemanticType:
        """Return the type of an expression with its refinement, for a place that keeps the value."""
        return self.node_types.get(id(node)) or UnknownType("untyped expression")

    def _contains_unknown(self, semantic_type: SemanticType) -> bool:
        # The type of each outer literal holds the same type object, so its answer is kept.
        known = self._unknown_types.get(id(semantic_type))
        if known is None:
            known = self._unknown_types[id(semantic_type)] = (semantic_type, self._finds_unknown(semantic_type))
        return known[1]

    def _finds_unknown(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, UnknownType):
            return True
        for attribute in ("inner", "success", "error", "element", "key", "value", "members", "elements", "arguments"):
            value = getattr(semantic_type, attribute, None)
            if isinstance(value, tuple) and any(self._contains_unknown(item) for item in value):
                return True
            if isinstance(value, SemanticType) and self._contains_unknown(value):
                return True
        return False

    def _contains_complex_value(
        self, semantic_type: SemanticType, seen_records: set[SemanticType] | None = None
    ) -> bool:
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
            if semantic_type in seen_records or too_deep_to_specialize(semantic_type):
                return False
            record = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
                record_type.name
            )
            if not isinstance(record, RecordSymbol):
                return False
            seen_records.add(semantic_type)  # The first complex value ends the search.
            bindings = (
                dict(zip(record.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            return any(
                self._contains_complex_value(self._substitute_type(field.type, bindings), seen_records)
                for field in record.fields.values()
            )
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
                code="E0381",
            )

    def _reject_complex_iteration(self, consumer: ASTNode, source_type: SemanticType) -> None:
        """Reject reading the complex values of a tuple one by one; other collections cannot hold them."""
        if isinstance(source_type, TupleType) and source_type.variadic:
            element = source_type.elements[0]
            self._reject_complex_collection_element(element, consumer)
            if self._contains_type_parameter(element):  # type: ignore[attr-defined]
                consumer.metadata["deferred_iteration_element"] = element

    def _validate_complex_collection_types(
        self, semantic_type: SemanticType, node: ASTNode, *, checked: bool = False
    ) -> None:
        """Reject complex elements and keys that have no hash; ``checked`` marks a part of an accepted element."""
        if isinstance(semantic_type, (ArrayType, CollectionType)):
            if not checked:
                self._reject_complex_collection_element(semantic_type.element, node)
            if semantic_type.name.startswith("set["):
                self._validate_hashable_key(semantic_type.element, node, use="Set element")  # type: ignore[attr-defined]
            self._validate_complex_collection_types(semantic_type.element, node, checked=True)
        elif isinstance(semantic_type, MatrixType):
            if problem := matrix_element_problem(semantic_type.element):
                self._raise_error(problem, node, TypeMismatchError, code="E0372")
        elif isinstance(semantic_type, MapType):
            if not checked:
                self._reject_complex_collection_element(semantic_type.key, node)
                self._reject_complex_collection_element(semantic_type.value, node)
            self._validate_hashable_key(semantic_type.key, node)  # type: ignore[attr-defined]
            self._validate_complex_collection_types(semantic_type.key, node, checked=True)
            self._validate_complex_collection_types(semantic_type.value, node, checked=True)
        elif isinstance(semantic_type, OptionType):
            self._validate_complex_collection_types(semantic_type.inner, node, checked=checked)
        elif isinstance(semantic_type, ResultType):
            self._validate_complex_collection_types(semantic_type.success, node, checked=checked)
            self._validate_complex_collection_types(semantic_type.error, node, checked=checked)
        elif isinstance(semantic_type, TupleType):
            for element in semantic_type.elements:
                self._validate_complex_collection_types(element, node, checked=checked)
        elif isinstance(semantic_type, UnionType):
            for member in semantic_type.members:
                self._validate_complex_collection_types(member, node, checked=checked)
        elif isinstance(semantic_type, FunctionType):
            # A function holds no value of these types, so the element that contains it says nothing of them.
            for parameter in semantic_type.parameters:
                self._validate_complex_collection_types(parameter, node)
            self._validate_complex_collection_types(semantic_type.returns, node)

    def _validate_specialized_generic_body(
        self,
        declaration: ASTNode,
        bindings: dict[str, SemanticType],
        call_node: ASTNode,
        valid: set[tuple[int, tuple[tuple[str, SemanticType], ...]]],
    ) -> None:
        """Check a generic body with concrete types, and every specialization that it calls.

        `valid` holds the specializations that earlier calls checked, and gets the ones found here.
        """
        seen: set[tuple[int, tuple[tuple[str, SemanticType], ...]]] = set()
        pending = [(declaration, bindings)]
        while pending:
            declaration, bindings = pending.pop()
            key = id(declaration), tuple(sorted(bindings.items()))
            if key in seen or key in valid:
                continue
            seen.add(key)
            if any(too_deep_to_specialize(value) for value in bindings.values()):
                function = getattr(declaration.value, "fn", declaration.value)
                function_name = getattr(function, "name", str(declaration.value))
                self._raise_error(
                    f"Generic specialization of '{function_name}' recursively expands type arguments",
                    call_node,
                    TypeMismatchError,
                    code="E0379",
                )
            pending.extend(self._check_specialized_body(declaration, bindings, call_node))
        valid |= seen

    def _check_specialized_body(
        self, declaration: ASTNode, bindings: dict[str, SemanticType], call_node: ASTNode
    ) -> list[tuple[ASTNode, dict[str, SemanticType]]]:
        """Check one body and return the specializations that it calls."""
        called: list[tuple[ASTNode, dict[str, SemanticType]]] = []
        pending_nodes = [declaration]
        body_types = declaration.metadata.get("specialization_node_types", {})
        while pending_nodes:
            body_node = pending_nodes.pop()
            if body_node.type == ASTType.MAIN_DECLARATION:
                continue
            if body_node is not declaration and body_node.type == ASTType.FUNCTION_DECLARATION:
                if body_node.value.type_parameters:
                    continue
            body_type = body_types.get(id(body_node), self.node_types.get(id(body_node)))
            if body_type is not None:
                body_type = self._substitute_type(body_type, bindings)
                self._validate_complex_collection_types(body_type, call_node)
                self._check_copies_end(body_type, body_node, call_node)  # type: ignore[attr-defined]
            if (check := body_node.metadata.get("deferred_element_check")) is not None:
                method, element = check
                element = self._substitute_type(element, bindings)  # type: ignore[attr-defined]
                if not isinstance(element, TypeParameterType):
                    self._check_member_element(method, element, call_node)  # type: ignore[attr-defined]
            if (matrix_source := body_node.metadata.get("matrix_source")) is not None:
                name, element, source = matrix_source
                element, source = (self._substitute_type(kind, bindings) for kind in (element, source))  # type: ignore[attr-defined]
                self._check_matrix_source(name, element, source, call_node)  # type: ignore[attr-defined]
            self._check_specialized_handle_rules(body_node, body_type, bindings, call_node)  # type: ignore[attr-defined]
            if (element := body_node.metadata.get("deferred_iteration_element")) is not None:
                self._reject_complex_collection_element(self._substitute_type(element, bindings), call_node)  # type: ignore[attr-defined]
            print_type = body_node.metadata.get("deferred_print_argument_type")
            if print_type is not None:
                self._check_specialized_text(body_node, self._substitute_type(print_type, bindings), call_node)  # type: ignore[attr-defined]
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
                        name: self._substitute_type(kind, bindings)  # type: ignore[attr-defined]
                        for name, kind in method_bindings.items()
                    }
                elif isinstance(target_declaration, ASTNode) and type_arguments:
                    nested_bindings = {name: value for name, value in bindings.items() if name not in target_parameters}
                    concrete_arguments = tuple(self._substitute_type(argument, bindings) for argument in type_arguments)
                    nested_bindings.update(zip(target_parameters, concrete_arguments, strict=True))
                if nested_bindings is not None and isinstance(target_declaration, ASTNode):
                    signature = body_node.metadata.get("specialized_signature")
                    if isinstance(signature, FunctionType):
                        specialized_signature = self._substitute_type(signature, bindings)
                        for parameter in specialized_signature.parameters:
                            self._validate_complex_collection_types(parameter, call_node)
                        self._validate_complex_collection_types(specialized_signature.returns, call_node)
                    called.append((target_declaration, nested_bindings))
            pending_nodes.extend(body_node.children)
            if isinstance(body_node.value, ASTNode):
                pending_nodes.append(body_node.value)
            for key in ("junction_receiver_expression", "junction_callable_receiver_expression"):
                if isinstance(receiver := body_node.metadata.get(key), ASTNode):
                    pending_nodes.append(receiver)
        return called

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

    def _selects_generic_class(self, kind: object) -> bool:
        """Report whether a declared type names a generic class specialization, or an enum with type arguments."""
        if isinstance(kind, UnionType):
            return any(isinstance(member, EnumType) and member.arguments for member in kind.members)
        if isinstance(kind, EnumType):
            return bool(kind.arguments)
        if isinstance(kind, GenericType):
            return isinstance(kind.base, ClassType)
        nested = [getattr(kind, name, None) for name in ("inner", "success", "error", "element", "key", "value")]
        return any(
            self._selects_generic_class(item)
            for item in (*nested, *getattr(kind, "elements", ()))
            if isinstance(item, SemanticType)
        )

    def _visit_declared(self, node: ASTNode, kind: SemanticType | None) -> Any:
        """Visit a value whose declared type may select the generic class it constructs.

        A collection literal takes the declared type when empty, and converts None to a declared Option. `Ok` and
        `Err` take the type of the variant they do not hold.
        """
        self._declare_wide_literal(node, kind)
        if (
            self._selects_generic_class(kind)
            or matrix_element_context(kind) is not None
            or converts_to_expected(node)
            or node.type in COLLECTION_LITERALS
            or node.type in JOINED_VALUES
            or node.type == ASTType.TUPLE_LITERAL
            or self._nested_result_context(kind) is not None  # type: ignore[attr-defined]
        ):
            return self._visit_expecting(node, kind)
        return self._safe_visit(node)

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
            self._raise_error(f"Cannot assign to captured variable '{name}'", node, code="E0366")

    def _note_replaced(self, symbol: VariableSymbol) -> None:
        """Record a module variable that a function assigns, which any call can then replace."""
        if self._function_return_types and symbol.codegen_name is not None:
            self._replaced_names.add(symbol.codegen_name)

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
        # An expression can be analyzed more than once, as a piped value is; its error is still one.
        distinct: dict[tuple[str, int | None, int | None], SemanticError] = {}
        for error in self.diagnostics:
            if not isinstance(error, FollowOnError):
                distinct.setdefault((error.message, error.line, error.column), error)
        self.diagnostics = list(distinct.values())
        if self.diagnostics:
            raise SemanticExceptionGroup("Semantic analysis errors occurred", self.diagnostics)
        result = AnalysisResult(
            self._ast,
            node_types=self.node_types,
            typed_nodes=self._typed_nodes,
            symbols=self.current_scope.symbols,
            scopes=self.scopes,
            diagnostics=self.diagnostics,
        )
        result.local_generic_functions = self._local_generic_functions
        result.has_local_defaults = self._has_local_defaults
        result["replaced_names"] = self._replaced_names
        result["uses_generators"] = self._uses_generators
        result["shown_protocols"] = self._shown_protocols
        result["shows_type_parameters"] = self._shows_type_parameters
        result["uses_async"] = self._uses_async
        return result

    def _check_large_literals(self) -> None:
        """Report each number that its final floating type rounds to infinity."""
        reported = set()
        for node in self._large_literals:
            kind = self._node_type(node)
            position = (node.token.line, node.token.column) if node.token else None
            if kind not in {FLOAT32, FLOAT64} or position in reported or fits_float(str(node.value), kind):
                continue
            reported.add(position)
            # float64 is an answer only for a number that fits it, where no type was declared.
            widen = "declared_literal_type" not in node.metadata and fits_float(str(node.value), FLOAT64)
            try:
                self._raise_error(
                    f"Value {node.value} out of range for {kind}",
                    node,
                    code="E0380",
                    note="A float literal is a float32 where nothing expects a float64" if widen else None,
                    help=f"Write `float64({node.value})`, or annotate the type as float64" if widen else None,
                )
            except SemanticError as error:
                self.diagnostics.append(error)

    def _analyze_bodies(self) -> AnalysisResult:
        body = self._ast.get("body", [])
        self._declare_protocols(body)
        self._declare_bound_lists()
        self._declare_classes(body)
        self._members_declared = True
        self._assumed_effects = self._effect_facts()
        for node in record_dependency_order(body):
            self._safe_visit(node)
        self._check_large_literals()
        for check, type_parameters in self._deferred_bound_checks:
            self._type_parameters = type_parameters
            try:
                check()
            except SemanticError as error:
                self.diagnostics.append(error)
        self._type_parameters = []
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
        valid: set[tuple[int, tuple[tuple[str, SemanticType], ...]]] = set()
        for declaration, bindings, call_node in self._deferred_generic_collection_checks:
            try:
                self._validate_specialized_generic_body(declaration, bindings, call_node, valid)
            except SemanticError as error:
                self.diagnostics.append(error)
                if error.code == "E0379":
                    break  # every other call into this growth would follow it to the same limit
        return self._finish()


__all__ = ["ANNOTATION_TYPES", "AnalyzerBase", "LITERAL_TYPES", "NodeVisitor"]
