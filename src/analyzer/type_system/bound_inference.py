"""Find type parameters through the protocols that name them, as `E` in `fn total[E, T: Iterable[E]](values: T)`."""

from __future__ import annotations

import re
from typing import Any

from src.analyzer.schema import SemanticError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol
from src.analyzer.type_parts import component_types
from src.analyzer.type_system.bounds import bound_text, protocol_base
from src.analyzer.types import FunctionType, GenericType, SemanticType, TypeParameterType
from src.parser.schema import ASTNode


def _parameters(kind: SemanticType) -> set[str]:
    return {part.name for part in component_types(kind) if isinstance(part, TypeParameterType)}


class BoundInferenceMixin:
    def _infer_from_bounds(
        self: Any, symbol: object, own: dict[str, str], bindings: dict[str, SemanticType], node: ASTNode
    ) -> None:
        """Bind the type parameters that only a bound names, from the types that the call gives to the others.

        ``own`` has the name of each type parameter in this call. A bound can depend on what another one finds.
        """
        bounds = {
            name: bound
            for name, bound in zip(
                getattr(symbol, "type_parameters", ()), getattr(symbol, "type_parameter_bounds", ()), strict=False
            )
            if bound is not None and name in own
        }
        if not bounds or all(name in bindings for name in own.values()):
            return
        marked = {name: TypeParameterType(unique) for name, unique in own.items()}
        self._push_type_parameters(tuple(own))
        try:
            # A conjunction stores its parameters on its parents, not on the anonymous protocol.
            targets = [
                (own[name], self._substitute_type(required, marked))
                for name, bound in bounds.items()
                for required in self._required_protocols(self._bound_protocol(bound, node, symbol))
            ]
        finally:
            self._pop_type_parameters()
        for _ in bounds:
            for name, target in targets:
                if name in bindings and not _parameters(target) <= bindings.keys():
                    self._infer_from_protocol(target, bindings[name], bindings, node)

    def _bound_note(self: Any, symbol: object, missing: str, bindings: dict[str, SemanticType]) -> str | None:
        """Say which bound should give a type parameter that is not known."""
        for name, bound in zip(
            getattr(symbol, "type_parameters", ()), getattr(symbol, "type_parameter_bounds", ()), strict=False
        ):
            text = (bound_text(bound) if isinstance(bound, ASTNode) else "") or ""
            if name in bindings and missing in re.findall(r"\w+", text):
                return (
                    f"'{missing}' comes from the bound `{text}` of '{name}', and {bindings[name]} does not satisfy it"
                )
        return None

    def _infer_from_protocol(
        self: Any, protocol_type: SemanticType, actual: SemanticType, bindings: dict[str, SemanticType], node: ASTNode
    ) -> None:
        """Bind the arguments of a generic protocol from a type that conforms to it, by the types of its methods.

        A type that does not conform binds nothing or something wrong. The check of the bound reports it afterwards.
        """
        names = _parameters(protocol_type) - bindings.keys()
        base = protocol_base(protocol_type)
        protocol = self._protocol_symbol(base.name) if names and base else None
        if not isinstance(protocol, ProtocolSymbol) or not isinstance(protocol_type, GenericType):
            return
        found: dict[str, SemanticType] = {}
        provided = self._type_parameter_bound_type(actual.name) if isinstance(actual, TypeParameterType) else actual
        same = (kind for kind in self._protocol_closure(provided) if isinstance(kind, GenericType)) if provided else ()
        applied = next((kind for kind in same if kind.base == protocol_type.base), None)
        if applied is not None:
            pairs = [*zip(protocol_type.arguments, applied.arguments, strict=False)]
        else:
            arguments = dict(zip(protocol.type_parameters, protocol_type.arguments, strict=False))
            pairs = [
                pair
                for name, method in protocol.methods.items()
                if not method.type_parameters
                and (given := self._requirement_signature(actual, name)) is not None
                and isinstance(method.type, FunctionType)
                # `self` has the type of the class that declares the method.
                for pair in (
                    *zip(method.type.parameters[1:], given.parameters[1:], strict=False),
                    (method.type.returns, given.returns),
                )
            ]
            pairs = [(self._substitute_type(wanted, arguments), given) for wanted, given in pairs]
        for wanted, given in pairs:
            try:
                self._infer_type_arguments(wanted, given, found, node)
            except SemanticError:
                continue
        bindings.update({name: found[name] for name in names & found.keys()})

    def _requirement_signature(self: Any, kind: SemanticType, name: str) -> FunctionType | None:
        """Return the signature of the method that a type has for a requirement of a protocol."""
        symbol = self._type_symbol(kind.base if isinstance(kind, GenericType) else kind)
        if not isinstance(symbol, ClassSymbol):
            return self._iteration_signature(kind, name)
        method = self._find_method(symbol, name)
        if not isinstance(method, FunctionSymbol) or method.type_parameters or method.is_static:
            return None
        bindings = self._class_type_bindings(kind, symbol)
        return self._method_signature(symbol, kind, name, method.type, bindings)
