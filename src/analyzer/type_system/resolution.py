"""Resolve annotations, type parameters and type AST nodes to semantic types."""

from __future__ import annotations

from typing import Any

from src.analyzer.comptime import UNKNOWN_INTEGER
from src.analyzer.matrix.elements import matrix_element_problem
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import (
    AliasSymbol,
    ClassSymbol,
    EffectSymbol,
    EnumSymbol,
    FunctionSymbol,
    HandleSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    RefinementSymbol,
    VariableSymbol,
)
from src.analyzer.types import (
    ArrayType,
    AssociatedType,
    BOOL,
    BYTE,
    CALLABLE,
    CHAR,
    COMPLEX,
    CSTRING,
    ClassType,
    CollectionType,
    ELLIPSIS,
    EntryType,
    FLOAT32,
    FLOAT64,
    FunctionType,
    GenericType,
    INT32,
    INT64,
    INT8,
    IteratorType,
    MapType,
    MatrixType,
    NONE,
    OBJECT,
    OptionType,
    CFunctionPointerType,
    PointerType,
    RangeType,
    ResultType,
    STRING,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
)
from src.lexer.token import TokenAnnotationTypes
from src.parser.generics import type_place, type_text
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

_BARE_EXAMPLES = {
    TokenAnnotationTypes.LIST: "list[int32]",
    TokenAnnotationTypes.SET: "set[int32]",
    TokenAnnotationTypes.MAP: "map[string, int32]",
    TokenAnnotationTypes.TUPLE: "tuple[int32, string]",
    TokenAnnotationTypes.ARRAY: "array[int32, 3]",
    TokenAnnotationTypes.CALLABLE: "Callable[int32, string]",
}

_GENERIC_EXAMPLES = {
    "Iterator": "Iterator[int32]",
    "Option": "Option[int32]",
    "Range": "Range[int32]",
    "Result": "Result[int32, string]",
    "Union": "Union[int32, string]",
}

_BUILTIN_ARITIES = {"iterator": 1, "list": 1, "map": 2, "option": 1, "range": 1, "result": 2, "set": 1}

_NOT_TYPES = {
    EffectSymbol: "an effect",
    FunctionSymbol: "a function",
    ModuleSymbol: "a module",
    VariableSymbol: "a variable",
}


def spelled(parameter: str) -> str:
    """Return a type parameter as the source spells it; see `_distinct_type_parameters`."""
    return parameter.rstrip("'")


class TypeParameterScope(dict[str, TypeParameterType]):
    """The type parameters that a declaration makes visible, and their bounds."""

    def __init__(self, names: tuple[str, ...], bounds: tuple[ASTNode | str | None, ...]) -> None:
        super().__init__({spelled(name): TypeParameterType(name) for name in names})
        self.bounds = dict(zip(names, bounds))


class TypeResolutionMixin:
    """Turn declared types into semantic types."""

    def _annotation_type(
        self: Any, annotation: Any, type_name: str | None = None, node: ASTNode | None = None
    ) -> SemanticType:
        """Resolve an annotation and optional named type to a semantic type; `node` is the place of an error."""
        if type_name:
            if type_name == "Self":
                if self._protocol_self_type is not None:
                    return self._protocol_self_type
                return self._declaring_class_type() if self._class_stack else UnknownType("Self outside class")
            parameter = self._lookup_type_parameter(type_name)
            if parameter is not None:
                return parameter
            if type_name in self._protocol_associated_types:
                return AssociatedType(type_name)
            symbol = self.current_scope.lookup(type_name)
            if symbol is None and type_name == "cstring":
                return CSTRING
            self._reject_value_name(symbol, type_name, node)
            if isinstance(symbol, AliasSymbol):
                return self._alias_type(symbol)
            if isinstance(symbol, HandleSymbol) and symbol.type_parameters:
                self._raise_error(f"Generic type '{type_name}' expects 1 argument(s), got 0", node, code="E0372")
            if symbol is None and type_name == "Matrix":
                return MatrixType(FLOAT64)
            if isinstance(symbol, ProtocolSymbol):
                if symbol.type_parameters:
                    self._raise_error(
                        f"Generic type '{type_name}' expects {len(symbol.type_parameters)} argument(s), got 0",
                        node,
                        code="E0372",
                    )
                return symbol.type
            if isinstance(symbol, RecordSymbol) and symbol.enum:
                return UnknownType("variant")  # The declaration of the name reports it, where its place is known.
            if symbol is None and node is not None:
                self._note_unknown_type(type_name, node)
            if isinstance(symbol, (EnumSymbol, RecordSymbol)) and symbol.type_parameters:
                self._raise_error(
                    f"Generic type '{type_name}' expects {len(symbol.type_parameters)} argument(s), got 0",
                    node,
                    code="E0372",
                )
            return (
                symbol.type
                if isinstance(symbol, (ClassSymbol, EnumSymbol, HandleSymbol, RecordSymbol, RefinementSymbol))
                else ClassType(type_name)
            )
        if node is not None:
            self._reject_bare_type(annotation, node)
        if annotation in ANNOTATION_TYPES:
            return ANNOTATION_TYPES[annotation]
        return UnknownType(f"unknown annotation: {annotation}")

    def _push_type_parameters(self: Any, names: tuple[str, ...], bounds: tuple[ASTNode | str | None, ...] = ()) -> None:
        """Make type parameters visible, with the `bounds` of a declaration that no scope can name yet."""
        self._type_parameters.append(TypeParameterScope(names, bounds))

    def _pop_type_parameters(self: Any) -> None:
        self._type_parameters.pop()

    def _type_parameter_names(self: Any, names: tuple[str, ...], node: ASTNode) -> tuple[str, ...]:
        seen: set[str] = set()
        for name in names:
            if name in seen:
                self._raise_error(f"Duplicate type parameter '{name}'", node, code="E0360")
            seen.add(name)
        return names

    @staticmethod
    def _distinct_type_parameters(names: tuple[str, ...], enclosing: tuple[str, ...]) -> tuple[str, ...]:
        """Return the names of the type parameters of a method or a local function inside the compiler.

        A type names a parameter by its text, and a body can use values of both. So a `T` that hides another `T` is
        named `T'`, which no source can spell.
        """
        distinct = []
        for name in names:
            while name in enclosing:
                name += "'"
            distinct.append(name)
        return tuple(distinct)

    def _lookup_type_parameter(self: Any, name: str) -> TypeParameterType | None:
        for parameters in reversed(self._type_parameters):
            if name in parameters:
                return parameters[name]
        return None

    def _type_parameter_bound(self: Any, name: str) -> ProtocolSymbol | None:
        """Find protocol bound declared by the active function or class."""
        if self._derived_bound is not None:
            return self._derived_bound
        return self._bound_symbol(self._declared_bound(name))

    def _type_parameter_bound_type(self: Any, name: str) -> SemanticType | None:
        """Resolve the full protocol bound, including its type arguments."""
        if self._derived_bound is not None:
            return self._derived_bound.type
        found = self._bound_declaration(name)
        bound = found[0] if found is not None else None
        if bound is None:
            bound = next(
                (scope.bounds[name] for scope in reversed(self._type_parameters) if name in scope.bounds), None
            )
        return self._bound_type(bound) if bound is not None else None

    def _declared_bound(self: Any, name: str) -> ASTNode | str | None:
        found = self._bound_declaration(name)
        return found[0] if found is not None else None

    def _bound_declaration(self: Any, name: str) -> tuple[ASTNode | str | None] | None:
        """Find the bound of a visible type parameter; None when no active declaration has the parameter."""
        function_name = self._current_function_name
        function_scope = self.current_scope
        if function_name == "<handler>" and self._handler_enclosing_functions:
            function_name, function_scope = self._handler_enclosing_functions[-1]
        if self._class_stack:
            class_symbol = self._class_stack[-1]
            method = class_symbol.methods.get(function_name)
            owner = method if method is not None and name in method.type_parameters else class_symbol
            if name in owner.type_parameters:
                return (owner.type_parameter_bounds[owner.type_parameters.index(name)],)
        symbol = function_scope.lookup(function_name)
        if isinstance(symbol, FunctionSymbol) and name in symbol.type_parameters:
            return (symbol.type_parameter_bounds[symbol.type_parameters.index(name)],)
        bound = self._enclosing_type_parameter_bound(name)
        return (bound,) if bound is not None else None

    def _enclosing_type_parameter_bound(self: Any, name: str) -> ASTNode | str | None:
        """Return the bound that a function around a local function declares for its type parameter."""
        for body in reversed(self._function_body_stack[:-1]):
            if name in body.value.type_parameters:
                return body.value.type_parameter_bounds[body.value.type_parameters.index(name)]
        return None

    def _declaring_class_type(self: Any) -> SemanticType:
        """Return what `Self` names: the enclosing class, applied to its own type parameters."""
        class_symbol = self._class_stack[-1]
        if not class_symbol.type_parameters:
            return class_symbol.type
        arguments = (TypeParameterType(name) for name in class_symbol.type_parameters)
        return GenericType(class_symbol.type, tuple(arguments))

    def _validate_named_type(self: Any, type_name: str, node: ASTNode) -> SemanticType:
        """Resolve a declared named type or raise an analysis error."""
        if type_name == "Self":
            if self._class_stack:
                return self._declaring_class_type()
            self._raise_error("'Self' is only valid inside a class", node, code="E0371")
        parameter = self._lookup_type_parameter(type_name)
        if parameter is not None:
            return parameter
        symbol = self.current_scope.lookup(type_name)
        if symbol is None and type_name == "cstring":
            return CSTRING
        if symbol is None and type_name == "Matrix":
            return MatrixType(FLOAT64)
        if symbol is None:
            self._reject_unknown_type(type_name, node)
        self._reject_variant_type(symbol, node)
        self._reject_value_name(symbol, type_name, node)
        self._reject_bare_generic(symbol, type_name, node)
        self._reject_static_protocol_value(symbol, node)
        if isinstance(symbol, AliasSymbol):
            return self._alias_type(symbol)
        return symbol.type

    def _reject_bare_type(self: Any, annotation: Any, node: ASTNode) -> None:
        """Reject `list`, `Callable`, and the like alone, which do not say what they hold or take."""
        if (example := _BARE_EXAMPLES.get(annotation)) is not None:
            name = example.partition("[")[0]
            self._raise_error(f"Type '{name}' needs type arguments, as in `{example}`", node, code="E0372")

    def _reject_value_name(self: Any, symbol: object, name: str, node: ASTNode | None) -> None:
        """Reject the name of something else than a type."""
        kind = next((text for symbol_type, text in _NOT_TYPES.items() if isinstance(symbol, symbol_type)), None)
        if kind is not None:
            self._raise_error(f"'{name}' is {kind}, not a type", node, code="E0361")

    def _reject_unknown_type(self: Any, name: str, node: ASTNode) -> None:
        """Reject a name without a declaration: no type at all, or a generic type of the compiler alone."""
        if name == "ptr":
            self._raise_error("ptr requires a target type: ptr[T]", node, code="E0333")
        if name == "Task":
            self._raise_error("Task requires a result type: Task[T]", node, code="E0374")
        if (example := _GENERIC_EXAMPLES.get(name)) is not None:
            self._raise_error(f"Type '{name}' needs type arguments, as in `{example}`", node, code="E0372")
        self._raise_error(f"Unknown type '{name}'", node, code="E0361")

    def _note_unknown_type(self: Any, name: str, node: ASTNode) -> None:
        """Reject a type name that no declaration gives. Until all names are declared, only keep it for the end."""
        if self._types_named:
            self._reject_unknown_type(name, node)
        self._unknown_type_names.append((name, node))

    def _report_unknown_types(self: Any) -> None:
        """Report the type names that no declaration gives, except on a line that has another kind of error."""
        reported = {error.line for error in self.diagnostics if error.code != "E0361"}
        for name, node in self._unknown_type_names:
            if self.current_scope.lookup(name) is not None or node.token.line in reported:
                continue
            try:
                self._reject_unknown_type(name, node)
            except SemanticError as error:
                self.diagnostics.append(error)
        self._unknown_type_names.clear()

    def _reject_bare_generic(self: Any, symbol: object, name: str, node: ASTNode) -> None:
        """Reject the name of a generic type alone, which says nothing about its parts."""
        if isinstance(symbol, (EnumSymbol, HandleSymbol, ProtocolSymbol, RecordSymbol)) and symbol.type_parameters:
            self._raise_error(
                f"Generic type '{name}' expects {len(symbol.type_parameters)} argument(s), got 0", node, code="E0372"
            )

    def _declared_type(self: Any, declaration: Any, node: ASTNode) -> SemanticType:
        declared = getattr(declaration, "declared_type", None)
        if declared is not None:
            return self._type_from_ast(declared)
        return self._annotation_type(declaration.var_type, declaration.type_name, type_place(declaration, node))

    def _type_from_ast(self: Any, node: ASTNode) -> SemanticType:
        if node.type == ASTType.ROW_TYPE:
            return self._row_type_from_ast(node)
        value = node.value
        if isinstance(value, SemanticType):
            # A parameter of an implicit constructor, whose type the module of the base has resolved.
            return value
        if node.type == ASTType.IDENTIFIER:
            if str(value) == "Self":
                if self._protocol_self_type is not None:
                    return self._protocol_self_type
                if not self._class_stack:
                    if self._types_named:
                        self._raise_error("'Self' is only valid inside a class", node, code="E0371")
                    return UnknownType("Self outside class")
                return self._declaring_class_type()
            self._reject_bare_type(value, node)
            if value in ANNOTATION_TYPES:
                return self._annotation_type(value)
            if str(value) == "cstring" and self.current_scope.lookup("cstring") is None:
                return CSTRING
            if str(value) == "Matrix" and self.current_scope.lookup("Matrix") is None:
                return MatrixType(FLOAT64)
            parameter = self._lookup_type_parameter(str(value))
            if parameter is not None:
                return parameter
            if str(value) in self._protocol_associated_types:
                return AssociatedType(str(value))
            symbol = self.current_scope.lookup(str(value))
            self._reject_variant_type(symbol, node)
            self._reject_value_name(symbol, str(value), node)
            self._reject_bare_generic(symbol, str(value), node)
            self._reject_static_protocol_value(symbol, node)
            if symbol is None:
                self._note_unknown_type(str(value), node)
                return UnknownType(f"unknown type: {value}")
            if isinstance(symbol, AliasSymbol):
                return self._alias_type(symbol)
            return symbol.type
        if node.type == ASTType.NAMED_ARGUMENT:
            # Only a protocol has associated types to bind; its generic type reads the names itself.
            self._raise_error(
                f"Type argument '{type_text(node)}' has a name, but only the associated types of a protocol have names",
                node,
                code="E0372",
                help=f"Write '{type_text(node.children[0])}'",
            )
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
            self._raise_error(f"Duplicate associated type binding '{duplicate}'", node, code="E0360")
        if named_associated and not isinstance(self.current_scope.lookup(str(value)), (ClassSymbol, ProtocolSymbol)):
            self._type_from_ast(next(child for child in node.children if child.type == ASTType.NAMED_ARGUMENT))
        if name == "array":
            if len(node.children) != 2:
                self._raise_error("Array type expects an element type and compile-time length", node, code="E0372")
            element = self._type_from_ast(node.children[0])
            self._reject_complex_collection_element(element, node)
            length = self._constant_integer(node.children[1])
            if length is None or length < 0 or length > 9223372036854775807:
                self._require_declared(node.children[1])
                length = self._unknown_length(node.children[1])
            elif length is UNKNOWN_INTEGER:
                length = self._unknown_length(node.children[1])
            if length is None or length < 0 or length > 9223372036854775807:
                self._raise_error(
                    "Array length must be a non-negative compile-time integer",
                    node,
                    code="E0380",
                    help=self._comptime_help(node.children[1]),
                )
            return ArrayType(element, length)
        positional_nodes = tuple(child for child in node.children if child.type != ASTType.NAMED_ARGUMENT)
        args = tuple(self._type_from_ast(child) for child in positional_nodes)
        if name in {"list", "set"} and len(args) == 1:
            self._reject_complex_collection_element(args[0], node)
            if name == "set":
                self._reject_handle_set_element(args[0], node)
                self._validate_hashable_key(args[0], node, use="Set element")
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
                self._raise_error("Tuple ellipsis must be the final type argument", node, code="E0372")
            return TupleType(args, variadic=False)
        if name == "option" and len(args) == 1:
            return OptionType(args[0])
        if name == "range" and len(args) == 1:
            if args[0] not in {BYTE, INT8, INT32, INT64}:
                self._raise_error("Range values require integer bounds", node, code="E0372")
            return RangeType(args[0])
        if name == "result" and len(args) == 2:
            return ResultType(args[0], args[1])
        if name == "iterator" and len(args) == 1:
            return IteratorType(args[0])
        if str(value) == "Task" and self.current_scope.lookup("Task") is None:
            # A user type named Task wins; the compiler-owned Task applies only when nothing else is declared.
            return self._task_type_from_ast(args, node)
        if str(value) == "Matrix" and self.current_scope.lookup("Matrix") is None:
            if len(args) != 1:
                self._raise_error("Matrix expects one element type: Matrix[T]", node, code="E0372")
            if problem := matrix_element_problem(args[0], self.module_name):
                self._raise_error(problem, node, code="E0372")
            return MatrixType(args[0])
        if str(value) == "ptr" and self.current_scope.lookup("ptr") is None:
            # A user type named ptr wins, as for Task.
            if len(args) != 1:
                self._raise_error("ptr expects one target type: ptr[T]", node, code="E0333")
            return PointerType(args[0])
        if str(value) == "cfn" and self.current_scope.lookup("cfn") is None:
            if not self._c_callback_parameter or not args:
                self._raise_error(
                    "cfn[...] is a C function pointer: only a parameter of an extern import can have this type"
                    if args
                    else "cfn expects its parameter types and a return type: cfn[P, ..., R]",
                    node,
                    code="E0350",
                )
            return CFunctionPointerType(FunctionType("cfn", tuple(args[:-1]), args[-1]))
        if name == "entry" and len(args) == 2:
            return EntryType(args[0], args[1])
        if name == "union":
            self._reject_none_union_member(UnionType(args), node)
            return UnionType(args)
        if name == "callable" and len(args) >= 1:
            self._validate_effect_names(node, tuple(node.metadata.get("effects", ())))
            return FunctionType(
                "callable",
                args[:-1],
                args[-1],
                effects=self._canonical_effects(node.metadata.get("effects", ())),
                pure="pure" in node.metadata,
            )
        symbol = self.current_scope.lookup(str(value))
        self._reject_variant_type(symbol, node)
        if isinstance(symbol, (EnumSymbol, RecordSymbol)):
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(
                    f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node, code="E0372"
                )
            for argument, argument_node in zip(args, positional_nodes, strict=True):
                if isinstance(argument, UnknownType) and argument_node.type == ASTType.IDENTIFIER:
                    self._raise_error(f"Unknown type '{argument_node.value}'", argument_node, code="E0361")
            self._validate_type_parameter_bounds(symbol, dict(zip(symbol.type_parameters, args, strict=True)), node)
            result = symbol.applied(args) if isinstance(symbol, EnumSymbol) else GenericType(symbol.type, args)
            self._validate_record_application_type(result, node)
            return result
        if isinstance(symbol, ClassSymbol) and symbol.type_parameters:
            if named_associated:
                self._raise_error(
                    f"Generic class '{symbol.name}' does not accept associated type bindings", node, code="E0372"
                )
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(
                    f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node, code="E0372"
                )
            for argument, argument_node in zip(args, positional_nodes, strict=True):
                if isinstance(argument, UnknownType) and argument_node.type == ASTType.IDENTIFIER:
                    self._raise_error(f"Unknown type '{argument_node.value}'", argument_node, code="E0361")
            bindings = dict(zip(symbol.type_parameters, args, strict=True))
            self._validate_type_parameter_bounds(symbol, bindings, node)
            result = GenericType(symbol.type, args, named_associated)
            if not self._contains_type_parameter(result) and not self._contains_unknown(result):
                self._deferred_generic_class_annotations.setdefault((id(symbol), args), (symbol, bindings, node))
            return result
        if isinstance(symbol, HandleSymbol) and symbol.type_parameters:
            if len(args) != 1 or named_associated:
                self._raise_error(
                    f"Generic type '{value}' expects 1 argument(s), got {len(node.children)}", node, code="E0372"
                )
            if isinstance(args[0], UnknownType) and positional_nodes[0].type == ASTType.IDENTIFIER:
                self._raise_error(f"Unknown type '{positional_nodes[0].value}'", positional_nodes[0], code="E0361")
            return self._substitute_type(symbol.type, {symbol.type_parameters[0]: args[0]})
        if isinstance(symbol, ProtocolSymbol):
            if "is_bound" not in node.metadata:
                self._reject_static_protocol_value(symbol, node)
            expected = len(symbol.type_parameters)
            if len(args) != expected:
                self._raise_error(
                    f"Generic type '{value}' expects {expected} argument(s), got {len(args)}", node, code="E0372"
                )
            for argument, argument_node in zip(
                args, (child for child in node.children if child.type != ASTType.NAMED_ARGUMENT), strict=True
            ):
                if isinstance(argument, UnknownType) and argument_node.type == ASTType.IDENTIFIER:
                    self._raise_error(f"Unknown type '{argument_node.value}'", argument_node, code="E0361")
            self._validate_type_parameter_bounds(symbol, dict(zip(symbol.type_parameters, args, strict=True)), node)
            invalid = [name for name, _ in named_associated if name not in symbol.associated_types]
            if invalid:
                self._raise_error(
                    f"Unknown associated type '{invalid[0]}' on protocol '{symbol.name}'", node, code="E0362"
                )
            for name, argument in named_associated:
                if isinstance(argument, UnknownType):
                    self._raise_error(f"Unknown type for associated binding '{name}'", node, code="E0361")
            canonical_bindings = tuple(
                (name, value)
                for name in symbol.associated_types
                for binding_name, value in named_associated
                if binding_name == name
            )
            return GenericType(symbol.type, args, canonical_bindings)
        if symbol is not None:
            self._raise_error(f"'{value}' is not a generic type", node, code="E0372")
        if (arity := _BUILTIN_ARITIES.get(name)) is not None:
            written = type_text(node).partition("[")[0]
            self._raise_error(
                f"Generic type '{written}' expects {arity} argument(s), got {len(args)}", node, code="E0372"
            )
        self._raise_error(f"Unknown generic type '{value}'", node, code="E0361")
        return UnknownType(f"unknown generic type: {value}")
