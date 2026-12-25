"""Generic call specialization and inference."""

from __future__ import annotations

from collections.abc import Collection
from functools import partial
from typing import Any, overload

from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import WEAK, ClassSymbol, ProtocolSymbol
from src.analyzer.type_parts import component_types, holds_refinement
from src.analyzer.types import (
    JSON,
    NONE,
    AssociatedType,
    ArrayType,
    ClassType,
    ClassValueType,
    CollectionType,
    FunctionType,
    EnumType,
    GenericType,
    IteratorType,
    TaskType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    ReceiverType,
    RangeType,
    ResultType,
    SemanticType,
    SenderType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
    WorkerType,
    substitute_type,
)
from src.analyzer.base import INSTANCE_MARK
from src.analyzer.open_types import close_type
from src.parser.schema import ASTNode, ASTType
from src.analyzer.type_system.bound_inference import BoundInferenceMixin
from src.analyzer.type_system.bounds import bound_text, protocol_base
from src.analyzer.type_system.rows import ROW_KIND

# The values that can come from the arms of a match.
_HOLDS_A_MATCH = frozenset(
    {ASTType.MATCH_EXPRESSION, ASTType.TERNARY_EXPRESSION, ASTType.TRY_EXPRESSION, ASTType.HANDLE_EXPRESSION}
)


def _has_method(symbol: object, method: object) -> bool:
    return isinstance(symbol, ClassSymbol) and any(own is method for own in symbol.methods.values())


class GenericAnalyzerMixin(BoundInferenceMixin):
    def _bound_protocol_symbol(self, name: str, owner: object):
        for module in self.modules.values():
            symbols = (*module.members.values(), *module.codegen_symbols.values())
            if any(candidate is owner or _has_method(candidate, owner) for candidate in symbols):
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
        return self._type_named(name)  # type: ignore[attr-defined]

    def _bound_protocol(self, bound: object, node: ASTNode, owner: object = None) -> SemanticType:
        """Return the protocol type of a bound, or raise at a bound that is not one."""
        if isinstance(bound, ASTNode):
            bound_type = self._bound_type(bound)  # type: ignore[attr-defined]
            if protocol_base(bound_type) is None:
                self._raise_error(f"Type bound '{bound_text(bound)}' is not a protocol", node, code="E0372")
            return bound_type
        protocol = self._bound_protocol_symbol(str(bound), owner)
        if protocol is None or not isinstance(protocol.type, ProtocolType):
            self._raise_error(f"Unknown protocol bound '{bound}'", node, code="E0361")
        if protocol.type.type_parameters:
            self._raise_error(
                f"Generic protocol bound '{protocol.name}' expects {len(protocol.type_parameters)} argument(s), got 0",
                node,
                code="E0372",
            )
        return protocol.type

    def _validate_type_parameter_bound_names(self, symbol: object, node: ASTNode) -> None:
        bounds = [bound for bound in getattr(symbol, "type_parameter_bounds", ()) if bound is not None]
        if not bounds:
            return
        # A bound can name the other type parameters of its declaration.
        self._push_type_parameters(getattr(symbol, "type_parameters", ()))  # type: ignore[attr-defined]
        try:
            for bound in bounds:
                if bound == ROW_KIND:
                    self._raise_error(  # type: ignore[attr-defined]
                        "Row tail parameters ('R: row') are only valid on functions and methods", node, code="E0314"
                    )
                self._bound_protocol(bound, node, symbol)
        finally:
            self._pop_type_parameters()  # type: ignore[attr-defined]

    def _validate_type_parameter_bounds(self, symbol: object, bindings: dict[str, SemanticType], node: ASTNode) -> None:
        self._reject_c_pointer_type_arguments(symbol, bindings, node)  # type: ignore[attr-defined]
        if getattr(symbol, "codegen_name", None) == WEAK:
            self._check_weak_target(bindings["T"], node)
        self._validate_type_parameter_bound_names(symbol, node)
        for name, bound in zip(
            getattr(symbol, "type_parameters", ()), getattr(symbol, "type_parameter_bounds", ()), strict=False
        ):
            if bound is None:
                continue
            value = bindings[name].wide or bindings[name]
            target = self._substitute_type(self._bound_protocol(bound, node, symbol), bindings)
            for required in self._required_protocols(target):  # type: ignore[attr-defined]
                required = self._substitute_type(required, bindings)
                protocol = protocol_base(required)
                assert protocol is not None
                self._reject_refined_arithmetic(bindings[name], protocol, node)  # type: ignore[attr-defined]
                if isinstance(value, TypeParameterType):
                    source = self._type_parameter_bound_type(value.name)
                    if not self._bound_covers(source, required):  # type: ignore[attr-defined]
                        shown = self._protocol_symbol(protocol.name)  # type: ignore[attr-defined]
                        label = shown.name if shown is not None else protocol.name
                        self._raise_error(
                            f"Type '{value}' does not conform to protocol '{label}'",
                            node,
                            code="E0304",
                            help=f"Use a type that satisfies protocol '{label}'",
                        )
                    continue
                check = partial(
                    self._validate_protocol_conformance,
                    protocol,
                    value,
                    node,
                    required.arguments if isinstance(required, GenericType) else (),
                    dict(required.associated_bindings) if isinstance(required, GenericType) else {},
                    error_code="E0304",
                )
                self._check_when_declared(check)  # type: ignore[attr-defined]

    def _check_weak_target(self, target: SemanticType, node: ASTNode) -> None:
        """Accept a class: its objects have an identity, and a count that tells when they are gone."""
        base = target.base if isinstance(target, GenericType) else target
        inside = isinstance(target, TypeParameterType) and self.module_name == "std.language.weak"  # type: ignore[attr-defined]
        if inside or isinstance(base, (ClassType, UnknownType)):
            return
        self._raise_error(  # type: ignore[attr-defined]
            f"A Weak refers to an object of a class, not to {target}",
            node,
            code="E0372",
            help="Put the value in a field of a class, and refer to its object",
        )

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
            types = self._call_argument_types(node, parameters, signature.parameter_names)
            parameters = self._sent_parameters(parameters, types)  # type: ignore[attr-defined]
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
            expected = self._expected_expression_type  # type: ignore[has-type]
            if expected is not None and holds_refinement(expected):
                # The arguments give the base type, and the place that takes the result can ask for its refinement.
                refined: dict[str, SemanticType] = {}
                self._infer_type_arguments(signature.returns, expected, refined, node)
                inferred.update({name: kind for name, kind in refined.items() if kind.wide == inferred.get(name)})
            values = [
                (parameter, self._node_type(argument))  # type: ignore[attr-defined]
                for parameter, argument in zip(parameters, argument_nodes, strict=True)
                if argument is not None
            ]
            self._infer_from_present_values(values, own.values(), inferred, node)  # type: ignore[attr-defined]
            self._infer_from_bounds(symbol, own, inferred, node)
            bindings = {name: inferred[unique] for name, unique in own.items() if unique in inferred}
            self._widen_to_json(symbol, bindings, zip(parameters, argument_nodes, strict=True))  # type: ignore[attr-defined]
        for name in type_parameters:
            if name not in bindings or isinstance(bindings[name], UnknownType) or self._is_open(bindings[name]):
                self._require_known_parts(node)  # type: ignore[attr-defined]
                note = self._bound_note(symbol, name, bindings)
                self._raise_error(f"Could not infer type parameter '{name}'", node, code="E0373", note=note)
        self._validate_type_parameter_bounds(symbol, {**(receiver_bindings or {}), **bindings}, node)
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
        selected: dict[str, SemanticType] = dict(bindings)
        if not explicit_nodes:
            # A generic call still open around this one, as in `show(Box(1))`, does not decide anything.
            chosen = self._expected_class_arguments(symbol, self._expected_expression_type)
            selected = {name: kind for name, kind in chosen.items() if not self._is_open(kind)}
        # In its own body, the class may keep its type parameters.
        own_body = bool(self._class_stack) and symbol is self._class_stack[-1]  # type: ignore[attr-defined]
        unbound = [name for name in type_parameters if name not in selected and not own_body]
        declared = {
            id(value): self._expected_literal(value, self._substitute_type(parameter, selected), unbound)  # type: ignore[attr-defined]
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
        arguments = self._call_argument_nodes(node, parameters, signature.parameter_names)
        self._fit_number_literals(  # type: ignore[attr-defined]
            [pair for pair in zip(parameters, arguments, strict=True) if pair[1] is not None], selected
        )
        inferred: dict[str, SemanticType] = {}
        values = [
            (parameter, self._node_type(argument))
            for parameter, argument in zip(parameters, arguments, strict=True)
            if argument is not None and not (argument.type == ASTType.JUNCTION_LITERAL and not argument.children)
        ]
        for parameter, kind in values:
            # What the declared type selects needs no argument, and `1` may still become an `int64`.
            self._infer_type_arguments(self._substitute_type(parameter, selected), kind, inferred, node)
        if not explicit_nodes:
            inferred.update(selected)
            self._infer_from_present_values(values, type_parameters, inferred, node)  # type: ignore[attr-defined]
            self._infer_from_bounds(symbol, {name: name for name in type_parameters}, inferred, node)
        bindings.update({name: bindings.get(name, value) for name, value in inferred.items()})
        resolved: tuple[Any, ...] = tuple(bindings.get(name) for name in type_parameters)
        for name, bound in zip(type_parameters, resolved, strict=True):
            # A type parameter of the enclosing body is a type: each specialized body asks for the class that it uses.
            if bound is None or isinstance(bound, UnknownType) or self._is_open(bound):
                self._require_known_parts(node)  # type: ignore[attr-defined]
                note = self._bound_note(symbol, name, bindings)
                self._raise_error(f"Could not infer type parameter '{name}'", node, code="E0373", note=note)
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
            specialized.pure,
        )
        if any(signature.defaults):
            node.metadata["default_type_substitutions"] = class_bindings
        node.metadata["resolved_type_arguments"] = resolved
        node.metadata["specialized_signature"] = specialized
        return specialized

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
        for argument, kind in zip(written, resolved, strict=True):
            if isinstance(kind, UnknownType):
                self._raise_error(f"Unknown type argument '{argument.value}'", argument, code="E0361")
        bindings = dict(zip(symbol.type_parameters, resolved, strict=True))
        self._validate_type_parameter_bounds(symbol, bindings, node)
        self._deferred_generic_class_checks.append((symbol, bindings, node))
        return GenericType(symbol.type, resolved)

    def _expected_class_arguments(self, symbol: ClassSymbol, expected: SemanticType | None) -> dict[str, SemanticType]:
        """Return the type arguments that the place of a new object gives to its class, if only one member of it does."""
        while isinstance(expected, OptionType):
            expected = expected.inner
        members = expected.members if isinstance(expected, UnionType) else (expected,)
        places = [kind for kind in members if isinstance(kind, GenericType) and isinstance(kind.base, ClassType)]
        chosen = [found for place in places if (found := self._selected_class_arguments(symbol, place))]
        return chosen[0] if len(chosen) == 1 else {}

    def _selected_class_arguments(self, symbol: ClassSymbol, expected: GenericType) -> dict[str, SemanticType]:
        """Return the type arguments a class needs to build the expected class or one of its subclasses."""
        if expected.base == symbol.type:
            return dict(zip(symbol.type_parameters, expected.arguments, strict=True))
        base = self._type_symbol(expected.base)  # type: ignore[attr-defined]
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
        # A base whose types are all known is checked where the class names it.
        for name, arguments in zip(symbol.bases, symbol.base_substitutions, strict=False):
            if any(map(self._contains_type_parameter, arguments.values())):  # type: ignore[attr-defined]
                base_bindings = {key: self._substitute_type(kind, class_bindings) for key, kind in arguments.items()}
                self._validate_specialized_generic_class(symbol.base_symbols[name], base_bindings, node)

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

    def _visit_call_arguments(
        self, node: ASTNode, signature: FunctionType, symbol: object = None, own: dict[str, str] | None = None
    ) -> list[ASTNode]:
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
        seen: list[tuple[SemanticType, SemanticType]] = []
        generic_values: list[tuple[SemanticType, ASTNode]] = []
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
                self._contextualize_spread_literals(argument, parameters, position)  # type: ignore[attr-defined]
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
            if generic is not None and seen and isinstance(parameters[0], SenderType):
                kind = self._sent_parameters((parameters[0], kind), [seen[0][1]])[1]  # type: ignore[attr-defined]
            elif generic is not None and value.type in _HOLDS_A_MATCH:
                kind = self._known_parameter(node, generic, signature.returns, hints)
            if self._is_json_argument(value, kind, symbol):  # type: ignore[attr-defined]
                kind = JSON
            result.append(self._visit_expecting(value, kind))
            if generic is not None:
                seen.append((generic, self._node_type(value)))  # type: ignore[attr-defined]
                generic_values.append((generic, value))
                try:
                    self._infer_type_arguments(generic, self._node_type(value), hints, value)  # type: ignore[attr-defined]
                except SemanticError:
                    pass
        hints = self._fit_number_literals(generic_values)  # type: ignore[attr-defined]
        if lambdas and seen:
            open_names = {
                part.name for kind, _ in seen for part in component_types(kind) if isinstance(part, TypeParameterType)
            }
            self._infer_hints_from_present_values(seen, open_names, hints, node)  # type: ignore[attr-defined]
            self._infer_from_bounds(symbol, own or {}, hints, node)
        for slot, value, generic in lambdas:
            result[slot] = self._visit_expecting(value, self._substitute_type(generic, hints))  # type: ignore[attr-defined]
        return result

    def _known_parameter(
        self, node: ASTNode, parameter: SemanticType, returns: SemanticType, hints: dict[str, SemanticType]
    ) -> SemanticType:
        """Return the type of a parameter as far as the arguments before it and the expected result tell it.

        Only a type parameter of the code around the call counts, which the arms of a match can say more about.
        """
        known: dict[str, SemanticType] = {}
        if self._expected_expression_type is not None:
            try:
                self._infer_type_arguments(returns, self._expected_expression_type, known, node)
            except SemanticError:
                known.clear()  # The call reports a result that does not fit.
        known |= hints
        return self._substitute_type(  # type: ignore[attr-defined, no-any-return]
            parameter,
            {name: kind for name, kind in known.items() if self._contains_type_parameter(kind)},  # type: ignore[attr-defined]
        )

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
            if previous is not None and (previous.wide == actual or actual.wide == previous):
                # A list keeps its refinement, and a value beside it gives the base type; the call checks the value.
                actual = previous if previous.wide is not None else actual
            elif previous is not None and previous != actual:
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
            (WorkerType, ("element",)),
            (SenderType, ("element",)),
            (ReceiverType, ("element",)),
            (MatrixType, ("element",)),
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
        elif (
            isinstance(expected, GenericType)
            and isinstance(actual, GenericType)
            and expected.base == actual.base
            or isinstance(expected, EnumType)
            and isinstance(actual, EnumType)
            and expected.symbol is actual.symbol
        ):
            for left, right in zip(expected.arguments, actual.arguments, strict=True):
                self._infer_type_arguments(left, right, bindings, node, error_code=error_code)
        elif isinstance(expected, GenericType) and isinstance(expected.base, ProtocolType):
            self._infer_from_protocol(expected, actual, bindings, node)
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
