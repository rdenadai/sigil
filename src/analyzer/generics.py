"""Generic call specialization and inference."""

from __future__ import annotations

from collections.abc import Collection
from functools import partial
from typing import Any, overload

from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    NONE,
    AssociatedType,
    ArrayType,
    ClassType,
    ClassValueType,
    CollectionType,
    FunctionType,
    FLOAT32,
    FLOAT64,
    GenericType,
    INT8,
    INT64,
    IteratorType,
    TaskType,
    JunctionType,
    MapType,
    OptionType,
    ProtocolType,
    RangeType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnknownType,
    can_assign,
    substitute_type,
)
from src.analyzer.base import INSTANCE_MARK
from src.analyzer.open_types import close_type
from src.parser.schema import ASTNode, ASTType
from src.analyzer.type_system.rows import ROW_KIND


def _holds_int8(kind: object) -> bool:
    """Tell whether ``kind`` stores an ``int8``, the one integer type narrower than a literal."""
    if kind == INT8:
        return True
    nested = [getattr(kind, name, None) for name in ("inner", "element", "key", "value")]
    return any(
        _holds_int8(item) for item in (*nested, *getattr(kind, "elements", ())) if isinstance(item, SemanticType)
    )


class GenericAnalyzerMixin:
    def _bound_protocol_symbol(self, name: str, owner: object):
        for module in self.modules.values():
            symbols = (*module.members.values(), *module.codegen_symbols.values())
            if any(candidate is owner for candidate in symbols):
                protocol = next(
                    (
                        candidate
                        for candidate in symbols
                        if isinstance(candidate, ProtocolSymbol) and candidate.name == name
                    ),
                    None,
                )
                if protocol is not None:
                    return protocol
        return self.current_scope.lookup(name)

    def _bound_protocol(
        self, bound: object, node: ASTNode, owner: object = None
    ) -> tuple[object, tuple[SemanticType, ...]]:
        if isinstance(bound, ASTNode):
            bound_type = self._type_from_ast(bound)
            protocol = self._bound_protocol_symbol(str(bound.value), owner)
            arguments = bound_type.arguments if isinstance(bound_type, GenericType) else ()
        else:
            protocol = self._bound_protocol_symbol(str(bound), owner) if bound else None
            arguments = ()
        if protocol is None:
            self._raise_error(f"Unknown protocol bound '{bound}'", node, code="E0361")
        if not isinstance(protocol.type, ProtocolType):
            name = bound.value if isinstance(bound, ASTNode) else bound
            self._raise_error(f"Type bound '{name}' is not a protocol", node, code="E0372")
        if protocol.type.type_parameters and not arguments:
            self._raise_error(
                f"Generic protocol bound '{protocol.name}' expects {len(protocol.type_parameters)} argument(s), got 0",
                node,
                code="E0372",
            )
        return protocol, arguments

    def _validate_type_parameter_bound_names(self, symbol: object, node: ASTNode) -> None:
        for bound in getattr(symbol, "type_parameter_bounds", ()):
            if bound is None:
                continue
            if bound == ROW_KIND:
                self._raise_error(  # type: ignore[attr-defined]
                    "Row tail parameters ('R: row') are only valid on functions and methods", node, code="E0314"
                )
            if not isinstance(bound, ASTNode):
                protocol = self._bound_protocol_symbol(str(bound), symbol)
                if protocol is None or not isinstance(protocol.type, ProtocolType):
                    self._raise_error(f"Unknown protocol bound '{bound}'", node, code="E0361")
            self._bound_protocol(bound, node, symbol)

    def _validate_type_parameter_bounds(self, symbol: object, bindings: dict[str, SemanticType], node: ASTNode) -> None:
        self._reject_c_pointer_type_arguments(symbol, bindings, node)  # type: ignore[attr-defined]
        self._validate_type_parameter_bound_names(symbol, node)
        for name, bound in zip(
            getattr(symbol, "type_parameters", ()), getattr(symbol, "type_parameter_bounds", ()), strict=False
        ):
            if bound is None:
                continue
            protocol, arguments = self._bound_protocol(bound, node, symbol)
            value = bindings[name]
            if isinstance(value, TypeParameterType):
                source = self._type_parameter_bound_type(value.name)
                if source is None:
                    forwarded = getattr(self, "_forwarded_type_parameter_bounds", {}).get(value.name)
                    if forwarded is not None:
                        source = (
                            self._type_from_ast(forwarded)
                            if isinstance(forwarded, ASTNode)
                            else self._annotation_type(None, forwarded)
                        )
                target = GenericType(protocol.type, arguments) if arguments else protocol.type
                if source is None or source != target:
                    self._raise_error(
                        f"Type '{value}' does not conform to protocol '{protocol.name}'",
                        node,
                        code="E0304",
                        help=f"Use a type that satisfies protocol '{protocol.name}'",
                    )
            else:
                associated_bindings = {}
                if isinstance(bound, ASTNode):
                    bound_type = self._type_from_ast(bound)
                    if isinstance(bound_type, GenericType):
                        associated_bindings = dict(bound_type.associated_bindings)
                check = partial(
                    self._validate_protocol_conformance,
                    protocol.type,
                    value,
                    node,
                    arguments,
                    associated_bindings,
                    error_code="E0304",
                )
                self._check_when_declared(check)  # type: ignore[attr-defined]

    def _base_type_bindings(
        self, class_symbol: ClassSymbol, base_name: str, receiver_type: SemanticType | None = None
    ) -> dict[str, SemanticType]:
        """Return the type arguments of a base of a class, found under its name in the resolution order."""
        initial = self._class_type_bindings(receiver_type, class_symbol) if receiver_type else {}
        if base_name == class_symbol.name:
            return initial
        target = class_symbol.base_symbols.get(base_name)

        def walk(owner: ClassSymbol, bindings: dict[str, SemanticType]) -> dict[str, SemanticType] | None:
            for parent_name, base_type in zip(owner.bases, owner.base_types, strict=False):
                parent = owner.base_symbols[parent_name]
                parent_type = self._substitute_type(base_type, bindings)
                arguments = parent_type.arguments if isinstance(parent_type, GenericType) else ()
                parent_bindings = dict(zip(parent.type_parameters, arguments, strict=True))
                if target is not None and parent.unique_name == target.unique_name:
                    return parent_bindings
                if (found := walk(parent, parent_bindings)) is not None:
                    return found
            return None

        return walk(class_symbol, initial) or {}

    def _method_signature(self, class_symbol, receiver_type, name, method, bindings):
        if name in class_symbol.methods:
            return self._substitute_type(method, bindings)
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.owner(base_name)
            if isinstance(base, ClassSymbol) and name in base.methods:
                return self._substitute_type(method, self._base_type_bindings(class_symbol, base_name, receiver_type))
        return self._substitute_type(method, bindings)

    def _call_instance(self, signature: FunctionType, symbol: object) -> tuple[FunctionType, dict[str, str]]:
        """Rename the type parameters of a called function to names that only this call has.

        The caller may have a `T` too, even the same one in a recursive call. Without this, an argument of the
        caller's `T` looks like one that leaves the `T` of the called function open.
        """
        names = getattr(symbol, "type_parameters", ())
        if not names:
            return signature, {}
        self._call_instances += 1  # type: ignore[attr-defined]
        mark = f"{INSTANCE_MARK}{self._call_instances}"  # type: ignore[attr-defined]
        own = {name: name + mark for name in names}
        renamed: dict[str, SemanticType] = {name: TypeParameterType(unique) for name, unique in own.items()}
        return self._substitute_type(signature, renamed), own

    @staticmethod
    def _is_open(kind: SemanticType, names: Collection[str] | None = None) -> bool:
        """Tell whether a type has a parameter of the calls `names` belong to, or of any call."""
        return any(
            isinstance(part, TypeParameterType)
            and (INSTANCE_MARK in part.name if names is None else part.name in names)
            for part in component_types(kind)
        )

    def _written_bindings(self: Any, names: tuple[str, ...], written: tuple[ASTNode, ...]) -> dict[str, SemanticType]:
        """Resolve the type arguments written for a function; none are written when the call infers them."""
        bindings = {}
        for name, argument in zip(names, written, strict=False):
            bindings[name] = self._type_from_ast(argument)
            if self._contains_unknown(bindings[name]):
                while inner := [
                    part for part in argument.children if self._contains_unknown(self._type_from_ast(part))
                ]:
                    argument = inner[0]
                self._raise_error(f"Unknown type argument '{argument.value}'", argument, code="E0361")
        return bindings

    def _explicit_signature(self, node: ASTNode, signature: FunctionType, own: dict[str, str]) -> FunctionType:
        """Apply the type arguments written in a call, so its arguments see the parameter types."""
        explicit_nodes = node.metadata.get("type_arguments", ())
        if not explicit_nodes or len(explicit_nodes) != len(own):
            return signature
        bindings = {name: self._type_from_ast(item) for name, item in zip(own.values(), explicit_nodes, strict=True)}
        return self._substitute_type(signature, bindings)

    def _specialize_call(
        self,
        node: ASTNode,
        signature: FunctionType,
        symbol: object,
        own: dict[str, str],
        *,
        receiver_bindings: dict[str, SemanticType] | None = None,
    ) -> FunctionType:
        type_parameters = getattr(symbol, "type_parameters", ())
        explicit_nodes = node.metadata.get("type_arguments", ())
        if explicit_nodes and len(explicit_nodes) != len(type_parameters):
            self._raise_error(
                f"Function '{node.value}' expects {len(type_parameters)} type argument(s), got {len(explicit_nodes)}",
                node,
                code="E0372",
            )
        if explicit_nodes and not type_parameters:
            self._raise_error(f"Function '{node.value}' is not generic", node, code="E0372")
        bindings = self._written_bindings(type_parameters, explicit_nodes)
        inferred: dict[str, SemanticType] = {}
        parameters = signature.parameters[1:] if signature.parameter_names[:1] == ("self",) else signature.parameters
        argument_nodes = self._call_argument_nodes(node, parameters, signature.parameter_names)
        if not explicit_nodes:
            for parameter, argument in zip(parameters, argument_nodes, strict=True):
                if argument is not None and not (argument.type == ASTType.JUNCTION_LITERAL and not argument.children):
                    if own:
                        self._require_known(self._node_type(argument))  # type: ignore[attr-defined]
                    self._infer_type_arguments(parameter, self._node_type(argument), inferred, node)
            # An argument such as `[]` takes the parameter's own type, so it decides nothing. None also fits
            # any Option, so the expected type decides.
            open_names = [
                name
                for name in own.values()
                if name not in inferred
                or self._is_open(inferred[name], own.values())
                or inferred[name] == NONE
                or self._contains_unknown(inferred[name])  # type: ignore[attr-defined]
            ]
            if open_names and self._expected_expression_type is not None:
                # The arguments decide first: the result may still convert to the expected type.
                wanted: dict[str, SemanticType] = {}
                self._infer_type_arguments(signature.returns, self._expected_expression_type, wanted, node)
                # What an enclosing call expects may be a parameter that it has not inferred yet.
                inferred.update(
                    {name: wanted[name] for name in open_names if name in wanted and not self._is_open(wanted[name])}
                )
            bindings = {name: inferred[unique] for name, unique in own.items() if unique in inferred}
        for name in type_parameters:
            if name not in bindings or isinstance(bindings[name], UnknownType) or self._is_open(bindings[name]):
                self._require_known_parts(node)  # type: ignore[attr-defined]
                self._raise_error(f"Could not infer type parameter '{name}'", node, code="E0373")
        self._validate_type_parameter_bounds(symbol, bindings, node)
        specialized = self._substitute_type(signature, {own[name]: kind for name, kind in bindings.items()})
        for parameter in specialized.parameters:
            self._validate_complex_collection_types(parameter, node)
        self._validate_complex_collection_types(specialized.returns, node)
        declaration = getattr(symbol, "declaration", None)
        if any(signature.defaults):
            node.metadata["default_type_substitutions"] = {**(receiver_bindings or {}), **bindings}
        if isinstance(declaration, ASTNode):
            body_bindings = {**(receiver_bindings or {}), **bindings}
            self._deferred_generic_collection_checks.append((declaration, body_bindings, node))
            if receiver_bindings is not None:
                node.metadata["specialized_method_body"] = (declaration, body_bindings)
        node.metadata["resolved_type_arguments"] = tuple(bindings[name] for name in type_parameters)
        node.metadata["specialized_signature"] = specialized
        return specialized

    def _specialize_class_call(self, node: ASTNode, signature: FunctionType, symbol: ClassSymbol) -> FunctionType:
        type_parameters = symbol.type_parameters
        explicit_nodes = node.metadata.get("type_arguments", ())
        if explicit_nodes and not type_parameters:
            self._raise_error(f"Class '{node.value}' is not generic", node, code="E0372")
        if explicit_nodes and len(explicit_nodes) != len(type_parameters):
            self._raise_error(
                f"Class '{node.value}' expects {len(type_parameters)} type argument(s), got {len(explicit_nodes)}",
                node,
                code="E0372",
            )
        bindings = (
            {
                name: self._type_from_ast(type_node)
                for name, type_node in zip(type_parameters, explicit_nodes, strict=True)
            }
            if explicit_nodes
            else {}
        )
        parameters = signature.parameters[1:] if signature.parameter_names[:1] == ("self",) else signature.parameters
        expected = self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        selected: dict[str, SemanticType] = dict(bindings)
        if not explicit_nodes and isinstance(expected, GenericType) and isinstance(expected.base, ClassType):
            selected = self._selected_class_arguments(symbol, expected)
        declared = {
            id(value): self._substitute_type(parameter, selected)
            for parameter, value in zip(
                parameters, self._call_argument_nodes(node, parameters, signature.parameter_names), strict=True
            )
            if value is not None
        }
        previous_expected = self._expected_expression_type
        self._expected_expression_type = None
        try:
            for argument in node.children:
                value = argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument
                if value.type != ASTType.JUNCTION_LITERAL or value.children:
                    self._visit_declared(value, declared.get(id(value)))
        finally:
            self._expected_expression_type = previous_expected
        inferred: dict[str, SemanticType] = {}
        for parameter, argument in zip(
            parameters, self._call_argument_nodes(node, parameters, signature.parameter_names), strict=True
        ):
            if argument is not None and not (argument.type == ASTType.JUNCTION_LITERAL and not argument.children):
                self._infer_type_arguments(parameter, self._node_type(argument), inferred, node)
        if not explicit_nodes:
            inferred.update(selected)
        bindings.update({name: bindings.get(name, value) for name, value in inferred.items()})
        resolved: tuple[Any, ...] = tuple(bindings.get(name) for name in type_parameters)
        open_arguments = self._accepts_open_arguments(symbol, resolved, written=bool(explicit_nodes))
        for name, bound in zip(type_parameters, resolved, strict=True):
            if (
                bound is None
                or isinstance(bound, UnknownType)
                or (not open_arguments and self._contains_type_parameter(bound))  # type: ignore[attr-defined]
            ):
                self._require_known_parts(node)  # type: ignore[attr-defined]
                self._raise_error(f"Could not infer type parameter '{name}'", node, code="E0373")
        self._validate_type_parameter_bounds(symbol, bindings, node)
        class_bindings = dict(zip(type_parameters, resolved, strict=True))
        self._deferred_generic_class_checks.append((symbol, class_bindings, node))
        specialized = self._substitute_type(signature, bindings)
        specialized = FunctionType(
            specialized.name,
            specialized.parameters,
            GenericType(symbol.type, resolved),
            specialized.parameter_names,
            specialized.defaults,
            specialized.effects,
            specialized.default_effects,
        )
        if any(signature.defaults):
            node.metadata["default_type_substitutions"] = class_bindings
        node.metadata["resolved_type_arguments"] = resolved
        node.metadata["specialized_signature"] = specialized
        return specialized

    def _accepts_open_arguments(self: Any, symbol: ClassSymbol, arguments: tuple[Any, ...], *, written: bool) -> bool:
        """Report whether class arguments may name type parameters of the enclosing body.

        A specialized body asks for the classes it names, so `Counter[T]()` gets a layout for each `T`. Arguments
        that are only inferred may be open just for the class itself, as in `Box(value)` in `Box[T]`.
        """
        if written:
            return True
        names = symbol.type_parameters
        return (
            bool(self._class_stack)
            and symbol is self._class_stack[-1]
            and arguments == tuple(self._lookup_type_parameter(name) for name in names)
            and not any(name in body.value.type_parameters for body in self._function_body_stack for name in names)
        )

    def _static_receiver_type(self: Any, node: ASTNode, symbol: ClassSymbol) -> SemanticType:
        """Return the class that `Box[int32].make(...)` names; a generic class needs its type arguments there."""
        written = node.metadata.get("type_arguments", ())
        if written and not symbol.type_parameters:
            self._raise_error(f"Class '{node.value}' is not generic", node, code="E0372")
        if len(written) != len(symbol.type_parameters):
            names = ", ".join(symbol.type_parameters)
            member = node.children[0]
            self._raise_error(
                f"Class '{node.value}' expects {len(symbol.type_parameters)} type argument(s), got {len(written)}",
                node,
                code="E0372",
                help=f"Write `{node.value}[{names}].{member.value}`, with a type in place of {names}"
                if member.type == ASTType.CALL_EXPRESSION
                else None,
            )
        if not written:
            return symbol.type
        resolved = tuple(self._type_from_ast(argument) for argument in written)
        open_arguments = self._accepts_open_arguments(symbol, resolved, written=True)
        for argument, kind in zip(written, resolved, strict=True):
            if isinstance(kind, UnknownType):
                self._raise_error(f"Unknown type argument '{argument.value}'", argument, code="E0361")
            if not open_arguments and self._contains_type_parameter(kind):
                self._raise_error(
                    f"Type argument '{kind}' of '{node.value}' is not a concrete type here", argument, code="E0372"
                )
        bindings = dict(zip(symbol.type_parameters, resolved, strict=True))
        self._validate_type_parameter_bounds(symbol, bindings, node)
        self._deferred_generic_class_checks.append((symbol, bindings, node))
        return GenericType(symbol.type, resolved)

    def _selected_class_arguments(self, symbol: ClassSymbol, expected: GenericType) -> dict[str, SemanticType]:
        """Return the type arguments a class needs to build the expected class or one of its subclasses."""
        if expected.base == symbol.type:
            return dict(zip(symbol.type_parameters, expected.arguments, strict=True))
        base = self.current_scope.lookup(expected.base.name) or self._lookup_symbol_by_codegen_name(expected.base.name)
        base_name = symbol.name_of_base(base) if isinstance(base, ClassSymbol) else None
        if base_name is None:
            return {}
        own = GenericType(symbol.type, tuple(TypeParameterType(name) for name in symbol.type_parameters))
        inherited = self._base_type_bindings(symbol, base_name, own)
        return {
            argument.name: kind
            for name, kind in zip(base.type_parameters, expected.arguments, strict=True)
            if isinstance(argument := inherited.get(name), TypeParameterType)
        }

    def _validate_specialized_generic_class(
        self, symbol: ClassSymbol, class_bindings: dict[str, SemanticType], node: ASTNode
    ) -> None:
        for attribute in symbol.attributes.values():
            self._validate_complex_collection_types(self._substitute_type(attribute.type, class_bindings), node)
        for method in symbol.methods.values():
            method_bindings = {
                name: value for name, value in class_bindings.items() if name not in method.type_parameters
            }
            specialized_method = self._substitute_type(method.type, method_bindings)
            for parameter in specialized_method.parameters:
                self._validate_complex_collection_types(parameter, node)
            self._validate_complex_collection_types(specialized_method.returns, node)
            if isinstance(method.declaration, ASTNode):
                self._deferred_generic_collection_checks.append((method.declaration, method_bindings, node))

    def _call_argument_types(
        self, node: ASTNode, parameters: tuple[SemanticType, ...], names: tuple[str, ...]
    ) -> list[SemanticType | None]:
        return [
            self._node_type(value) if value is not None else None
            for value in self._call_argument_nodes(node, parameters, names)
        ]

    def _call_argument_nodes(
        self, node: ASTNode, parameters: tuple[SemanticType, ...], names: tuple[str, ...]
    ) -> list[ASTNode | None]:
        values: list[ASTNode | None] = [None] * len(parameters)
        names = names[1:] if names[:1] == ("self",) else names
        indices = {name: index for index, name in enumerate(names)}
        position = 0
        for argument in node.children:
            if argument.type == ASTType.SPREAD_EXPRESSION:
                for item in self._call_spread_items(argument):  # type: ignore[attr-defined]
                    if position < len(values):
                        values[position] = item
                    position += 1
                continue
            if argument.type == ASTType.NAMED_ARGUMENT:
                index = indices.get(str(argument.value))
                if index is not None:
                    values[index] = argument.children[0]
            elif position < len(values):
                values[position] = argument
                position += 1
        return values

    def _visit_call_arguments(self, node: ASTNode, signature: FunctionType) -> list[ASTNode]:
        """Visit arguments with parameter types available as expected context."""
        parameters = signature.parameters[1:] if signature.parameter_names[:1] == ("self",) else signature.parameters
        names = (
            signature.parameter_names[1:] if signature.parameter_names[:1] == ("self",) else signature.parameter_names
        )
        indices = {name: index for index, name in enumerate(names)}
        position = 0
        result: list[ASTNode] = []
        # A lambda whose parameter type is a type parameter is visited last, once the other
        # arguments have bound it, so an unannotated lambda parameter gets the concrete type.
        hints: dict[str, SemanticType] = {}
        lambdas: list[tuple[int, ASTNode, SemanticType]] = []
        for argument in node.children:
            if argument.type == ASTType.SPREAD_EXPRESSION:
                previous = self._expected_expression_type
                source = argument.children[0]
                self._expected_expression_type = (
                    TupleType(tuple(parameters[position : position + len(source.children)]))
                    if source.type == ASTType.TUPLE_LITERAL
                    else None
                )
                self._declare_wide_literal(argument, self._expected_expression_type)
                try:
                    result.append(self._safe_visit(argument))
                finally:
                    self._expected_expression_type = previous
                self._contextualize_spread_literals(argument, parameters, position)
                position += len(self._call_spread_items(argument))  # type: ignore[attr-defined]
                continue
            index = indices.get(str(argument.value)) if argument.type == ASTType.NAMED_ARGUMENT else position
            value = argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument
            if argument.type != ASTType.NAMED_ARGUMENT:
                position += 1
            kind = parameters[index] if index is not None and index < len(parameters) else None
            generic = kind if kind is not None and self._contains_type_parameter(kind) else None  # type: ignore[attr-defined]
            if generic is not None and value.type == ASTType.LAMBDA_EXPRESSION:
                lambdas.append((len(result), value, generic))
                result.append(value)
                continue
            result.append(self._visit_expecting(value, kind))
            if generic is not None:
                try:
                    self._infer_type_arguments(generic, self._node_type(value), hints, value)  # type: ignore[attr-defined]
                except SemanticError:
                    pass
        for slot, value, generic in lambdas:
            result[slot] = self._visit_expecting(value, self._substitute_type(generic, hints))  # type: ignore[attr-defined]
        return result

    def _contextualize_spread_literals(self, argument, parameters, position):
        source = argument.children[0]
        if source.type != ASTType.TUPLE_LITERAL:
            return
        for offset, item in enumerate(source.children):
            index = position + offset
            if index >= len(parameters):
                continue
            expected = parameters[index]
            while isinstance(expected, OptionType):
                expected = expected.inner
            if not item.children and (
                item.type == ASTType.LIST_LITERAL
                and isinstance(expected, CollectionType)
                and expected.name.startswith("list[")
                or item.type == ASTType.ARRAY_LITERAL
                and isinstance(expected, ArrayType)
                and expected.length == 0
                or item.type == ASTType.MAP_LITERAL
                and isinstance(expected, MapType)
            ):
                self._record_type(item, expected)
                continue
            if item.type == ASTType.TUPLE_LITERAL and isinstance(expected, TupleType):
                nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[item], token=item.token)
                element_types = expected.elements * len(item.children) if expected.variadic else expected.elements
                self._contextualize_spread_literals(nested, element_types, 0)
                continue
            if (
                item.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL, ASTType.ARRAY_LITERAL}
                and isinstance(expected, (CollectionType, ArrayType))
                and item.children
            ):
                for child in item.children:
                    if child.type == ASTType.SPREAD_EXPRESSION and child.children[0].type == ASTType.LIST_LITERAL:
                        wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[child.children[0]], token=child.token)
                        nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=child.token)
                        self._contextualize_spread_literals(nested, (expected,), 0)
                        self._record_type(child, self._node_type(child.children[0]))
                direct = [child for child in item.children if child.type != ASTType.SPREAD_EXPRESSION]
                children = ASTNode(type=ASTType.TUPLE_LITERAL, children=direct, token=item.token)
                nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[children], token=item.token)
                self._contextualize_spread_literals(nested, (expected.element,) * len(direct), 0)
                if any(
                    child.type == ASTType.SPREAD_EXPRESSION and not isinstance(self._node_type(child), CollectionType)
                    for child in item.children
                ):
                    continue
                element_type = self._common_elements(
                    tuple(
                        self._node_type(child).element
                        if child.type == ASTType.SPREAD_EXPRESSION
                        else self._node_type(child)
                        for child in item.children
                    ),
                    declared=True,
                )
                element_type = self._declared_protocol_element(element_type, expected.element, item)  # type: ignore[attr-defined]
                kind = (
                    ArrayType(element_type, len(item.children))
                    if item.type == ASTType.ARRAY_LITERAL
                    else CollectionType("set" if item.type == ASTType.SET_LITERAL else "list", element_type)
                )
                self._record_type(item, kind)
                continue
            if item.type == ASTType.MAP_LITERAL and isinstance(expected, MapType) and item.children:
                keys = [child.children[0] for child in item.children]
                entries = [child.children[1] for child in item.children]
                key_tuple = ASTNode(type=ASTType.TUPLE_LITERAL, children=keys, token=item.token)
                key_spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[key_tuple], token=item.token)
                self._contextualize_spread_literals(key_spread, (expected.key,) * len(keys), 0)
                children = ASTNode(type=ASTType.TUPLE_LITERAL, children=entries, token=item.token)
                nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[children], token=item.token)
                self._contextualize_spread_literals(nested, (expected.value,) * len(entries), 0)
                self._record_type(
                    item,
                    MapType(
                        self._common_elements(tuple(self._node_type(key) for key in keys), declared=True),
                        self._declared_protocol_element(  # type: ignore[attr-defined]
                            self._common_elements(tuple(self._node_type(value) for value in entries), declared=True),
                            expected.value,
                            item,
                        ),
                    ),
                )
                continue
            self._contextualize_integer_literal(item, expected)
        tuple_type = TupleType(tuple(self._node_type(item) for item in source.children))
        self._record_type(source, tuple_type)
        self._record_type(argument, tuple_type)
        for item, kind in zip(argument.metadata.get("spread_items", ()), tuple_type.elements):
            self._record_type(item, kind)

    def _contextualize_literal(self, value, expected):
        """Give the integer literals in ``value`` the ``int8`` type ``expected`` declares for them.

        Wider types already accept a literal. A value that fits as it is keeps its type, so
        its other diagnostics are not reported twice.
        """
        if not _holds_int8(expected) or can_assign(expected, self._node_type(value)):
            return
        if value.type not in {
            ASTType.TUPLE_LITERAL,
            ASTType.LIST_LITERAL,
            ASTType.SET_LITERAL,
            ASTType.ARRAY_LITERAL,
            ASTType.MAP_LITERAL,
        }:
            self._contextualize_integer_literal(value, expected)
            return
        wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[value], token=value.token)
        spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=value.token)
        self._contextualize_spread_literals(spread, (expected,), 0)

    def _contextualize_integer_literal(self, item, expected):
        while isinstance(expected, OptionType):
            expected = expected.inner
        literal = item.type == ASTType.INTEGER_LITERAL or (
            item.type == ASTType.UNARY_EXPRESSION
            and len(item.children) == 1
            and item.children[0].type == ASTType.INTEGER_LITERAL
        )
        if not literal:
            return
        self._validate_literal_range(expected, item, item)
        if expected == INT8:
            self._adopt_operand_type(item, expected)  # type: ignore[attr-defined]
            return
        if expected not in {INT64, FLOAT32, FLOAT64}:
            return
        number = self._constant_integer(item)
        if expected == INT64 or number is not None and not -(1 << 31) <= number < (1 << 31):
            self._record_type(item, expected)
            if item.type == ASTType.UNARY_EXPRESSION:
                self._record_type(item.children[0], expected)

    def _infer_type_arguments(
        self,
        expected: SemanticType,
        actual: SemanticType,
        bindings: dict[str, SemanticType],
        node: ASTNode,
        *,
        error_code: str = "E0373",
    ) -> None:
        if isinstance(expected, TypeParameterType) and isinstance(actual, JunctionType):
            if not actual.members or any(member != actual.members[0] for member in actual.members[1:]):
                self._raise_error(
                    f"Cannot infer type parameter '{expected.name.removeprefix('$')}' from heterogeneous junction",
                    node,
                    TypeMismatchError,
                    code=error_code,
                )
            self._infer_type_arguments(expected, actual.members[0], bindings, node, error_code=error_code)
            return
        if isinstance(expected, (TypeParameterType, AssociatedType)):
            previous = bindings.get(expected.name)
            if isinstance(previous, TypeParameterType) and (previous == expected or self._is_open(previous)):
                bindings[expected.name] = actual  # The part before left it open, as `[]` does.
                return
            if previous is not None and actual == expected and self._is_open(expected):
                return
            if previous is not None:
                previous, actual = close_type(previous, actual), close_type(actual, previous)
            if previous is not None and previous != actual:
                if isinstance(expected, AssociatedType):
                    self._raise_error(
                        f"Associated type '{expected.name}' has conflicting inferred bindings: {previous} and {actual}",
                        node,
                        code=error_code,
                    )
                self._raise_error(
                    f"Conflicting inference for type parameter '{expected.name.removeprefix('$')}': {previous} and {actual}",
                    node,
                    code=error_code,
                )
            bindings[expected.name] = actual
            return
        pairs = (
            (CollectionType, ("element",)),
            (MapType, ("key", "value")),
            (OptionType, ("inner",)),
            (ResultType, ("success", "error")),
            (RangeType, ("element",)),
            (IteratorType, ("element",)),
            (TaskType, ("result",)),
        )
        if isinstance(expected, ClassValueType) and isinstance(actual, ClassValueType):
            self._infer_type_arguments(expected.instance, actual.instance, bindings, node)
            return
        if isinstance(expected, JunctionType) and isinstance(actual, JunctionType) and expected.mode == actual.mode:
            if len(expected.members) == 1:
                expected_member = expected.members[0]
                if isinstance(expected_member, TypeParameterType) and any(
                    member != actual.members[0] for member in actual.members[1:]
                ):
                    self._raise_error(
                        f"Cannot infer type parameter '{expected_member.name.removeprefix('$')}' from heterogeneous junction",
                        node,
                        TypeMismatchError,
                        code=error_code,
                    )
                for member in actual.members:
                    self._infer_type_arguments(expected_member, member, bindings, node)
            else:
                fixed = [member for member in expected.members if not self._contains_type_parameter(member)]
                remaining = [
                    member
                    for member in dict.fromkeys(actual.members)
                    if not any(self._junction_member_assignable(allowed, member, node) for allowed in fixed)
                ]
                generic = [member for member in expected.members if self._contains_type_parameter(member)]
                generic.sort(key=lambda member: isinstance(member, TypeParameterType))
                for expected_member in generic:
                    match = next(
                        (
                            member
                            for member in remaining
                            if isinstance(expected_member, TypeParameterType)
                            or type(expected_member) is type(member)
                            and (not isinstance(expected_member, GenericType) or expected_member.base == member.base)
                        ),
                        None,
                    )
                    if match is not None:
                        remaining.remove(match)
                        self._infer_type_arguments(expected_member, match, bindings, node)
            return
        for type_class, fields in pairs:
            if isinstance(expected, type_class) and isinstance(actual, type_class):
                for field in fields:
                    self._infer_type_arguments(
                        getattr(expected, field), getattr(actual, field), bindings, node, error_code=error_code
                    )
                return
        if isinstance(expected, TupleType) and isinstance(actual, TupleType):
            for left, right in zip(expected.elements, actual.elements, strict=False):
                self._infer_type_arguments(left, right, bindings, node, error_code=error_code)
        elif isinstance(expected, ArrayType) and isinstance(actual, ArrayType) and expected.length == actual.length:
            self._infer_type_arguments(expected.element, actual.element, bindings, node, error_code=error_code)
        elif isinstance(expected, GenericType) and isinstance(actual, GenericType) and expected.base == actual.base:
            for left, right in zip(expected.arguments, actual.arguments, strict=True):
                self._infer_type_arguments(left, right, bindings, node, error_code=error_code)
        elif isinstance(expected, FunctionType) and isinstance(actual, FunctionType):
            for left, right in zip(expected.parameters, actual.parameters, strict=False):
                self._infer_type_arguments(left, right, bindings, node, error_code=error_code)
            self._infer_type_arguments(expected.returns, actual.returns, bindings, node, error_code=error_code)

    @overload
    @staticmethod
    def _substitute_type(semantic_type: FunctionType, bindings: dict[str, SemanticType]) -> FunctionType: ...

    @overload
    @staticmethod
    def _substitute_type(semantic_type: SemanticType, bindings: dict[str, SemanticType]) -> SemanticType: ...

    @staticmethod
    def _substitute_type(semantic_type: SemanticType, bindings: dict[str, SemanticType]) -> SemanticType:
        return substitute_type(semantic_type, bindings)
