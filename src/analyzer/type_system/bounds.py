"""Protocols that extend others, bounds that join several protocols, and static requirements."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

from src.analyzer.schema import SemanticError
from src.analyzer.symbols import FunctionSymbol, ProtocolSymbol, qualified_codegen_name
from src.analyzer.type_system.rows import is_row_type
from src.analyzer.types import FunctionType, GenericType, ProtocolType, SemanticType, UnknownType, substitute_type
from src.parser.generics import type_text
from src.parser.schema import ASTNode, ASTType

# The metadata of a bound that a derive adds to those of the source, which can name the same protocol.
ADDED_BOUND = "added_bound"


def bound_text(bound: str | ASTNode | None) -> str | None:
    """Write a bound as text, so that the same bound of two declarations compares equal."""
    if isinstance(bound, ASTNode) and bound.type == ASTType.BOUND_LIST:
        return " & ".join(map(type_text, bound.children))
    return type_text(bound) if isinstance(bound, ASTNode) else bound


def is_bound_list(symbol: object) -> bool:
    """`A & B` is a protocol without a name: a bound can be one, and the type of a value cannot."""
    return (
        isinstance(symbol, ProtocolSymbol)
        and isinstance(symbol.declaration, ASTNode)
        and symbol.declaration.type == ASTType.BOUND_LIST
    )


def protocol_base(kind: object) -> ProtocolType | None:
    base = kind.base if isinstance(kind, GenericType) else kind
    return base if isinstance(base, ProtocolType) else None


def protocol_bindings(kind: SemanticType) -> dict[str, SemanticType]:
    """Return what the type parameters and the associated types of a protocol mean in one application of it."""
    if not isinstance(kind, GenericType) or not isinstance(kind.base, ProtocolType):
        return {}
    return {
        **dict(zip(kind.base.type_parameters, kind.arguments, strict=True)),
        **dict(kind.associated_bindings),
    }


def protocol_closure(
    kind: SemanticType,
    symbol_of: Callable[[str], ProtocolSymbol | None],
    parents_of: Callable[[ProtocolSymbol], tuple[SemanticType, ...]] = lambda symbol: symbol.parents or (),
) -> tuple[SemanticType, ...]:
    """Return a protocol and every protocol that it extends, each once, with the type arguments they get."""
    found: dict[SemanticType, None] = {}
    pending: list[tuple[SemanticType, frozenset[str]]] = [(kind, frozenset())]
    while pending:
        current, path = pending.pop()
        base = protocol_base(current)
        symbol = symbol_of(base.name) if base is not None else None
        # A cycle is reported at its declaration.
        if base is None or symbol is None or base.name in path or current in found:
            continue
        found[current] = None
        bindings = protocol_bindings(current)
        for parent in reversed(parents_of(symbol)):
            pending.append((_applied_parent(parent, bindings, symbol_of), path | {base.name}))
    return tuple(found)


def _applied_parent(
    parent: SemanticType, bindings: dict[str, SemanticType], symbol_of: Callable[[str], ProtocolSymbol | None]
) -> SemanticType:
    """Give a parent the type arguments of its child, and the associated types that the child has bound."""
    applied = substitute_type(parent, bindings)
    base = protocol_base(applied)
    symbol = symbol_of(base.name) if base is not None else None
    if symbol is None or not symbol.associated_types:
        return applied
    known = dict(applied.associated_bindings) if isinstance(applied, GenericType) else {}
    associated = tuple(
        (name, known.get(name) or bindings[name])
        for name in symbol.associated_types
        if name in known or name in bindings
    )
    if not associated:
        return applied
    arguments = applied.arguments if isinstance(applied, GenericType) else ()
    return GenericType(symbol.type, arguments, associated)


def _is_pure(member: object) -> bool:
    return isinstance(member, FunctionSymbol) and getattr(member.type, "pure", False)


def _is_method(member: object) -> bool:
    return isinstance(member, FunctionSymbol) and isinstance(member.type, FunctionType)


def _without_purity(member: Any) -> SemanticType:
    """The type of a member; whether a method is pure is no difference, but what a field holds is one."""
    return replace(member.type, pure=False) if _is_method(member) else member.type


def _member_kind(member: object) -> str:
    if not isinstance(member, FunctionSymbol):
        return "field"
    return "static method" if member.is_static else "method"


def _narrows(protocol: SemanticType, target: SemanticType) -> bool:
    """Tell whether `protocol` is `target` with more associated types given: `Source[Item=int32]` is a `Source`."""
    if not isinstance(protocol, GenericType) or protocol_base(protocol) != protocol_base(target):
        return False
    arguments = target.arguments if isinstance(target, GenericType) else ()
    given = target.associated_bindings if isinstance(target, GenericType) else ()
    return protocol.arguments == arguments and set(given) <= set(protocol.associated_bindings)


class ProtocolBoundMixin:
    """Resolve the parents of protocols and the bounds of type parameters."""

    # Parents.

    def _protocol_symbol(self: Any, name: str) -> ProtocolSymbol | None:
        symbol = self._type_named(name)
        return symbol if isinstance(symbol, ProtocolSymbol) else None

    def _protocol_parents(self: Any, protocol: ProtocolSymbol) -> tuple[SemanticType, ...]:
        """Resolve the parents of a protocol the first time something needs them."""
        if protocol.parents is None:
            protocol.parents = ()
            nodes = getattr(getattr(protocol.declaration, "value", None), "parents", ())
            if nodes:
                protocol.parents = self._resolve_protocol_parents(protocol, nodes)
        return protocol.parents

    def _resolve_protocol_parents(
        self: Any, protocol: ProtocolSymbol, nodes: tuple[ASTNode, ...]
    ) -> tuple[SemanticType, ...]:
        try:
            with self._protocol_scope(protocol.declaration):
                parents = []
                for node in nodes:
                    parent = self._bound_type(node)
                    if isinstance(parent, UnknownType):
                        self._raise_error(f"Unknown protocol '{type_text(node)}'", node, code="E0361")
                    if protocol_base(parent) is None or is_row_type(parent):
                        self._raise_error(
                            f"Protocol '{protocol.name}' can extend only protocols, and '{type_text(node)}' is not one",
                            node,
                            code="E0372",
                        )
                    if parent in parents:
                        self._raise_error(
                            f"Protocol '{protocol.name}' names the parent '{type_text(node)}' twice", node, code="E0386"
                        )
                    parents.append(parent)
        except SemanticError:
            protocol.parents = None  # Every use of the protocol reports the error, which counts once.
            raise
        return tuple(parents)

    def _protocol_closure(self: Any, kind: SemanticType) -> tuple[SemanticType, ...]:
        return protocol_closure(kind, self._protocol_symbol, self._protocol_parents)

    def _extends_protocol(self: Any, value: SemanticType, target: SemanticType) -> bool:
        """Report whether a protocol value can become a value of another protocol, which it extends."""
        return (
            protocol_base(target) is not None
            and protocol_base(value) is not None
            and target in self._protocol_closure(value)[1:]
        )

    def _inherit_protocol_members(self: Any, protocol: ProtocolSymbol, node: ASTNode) -> None:
        """Start the members of a protocol with those of its parents, which must agree with each other."""
        own = protocol.type.name
        ancestors = [
            ancestor for parent in self._protocol_parents(protocol) for ancestor in self._protocol_closure(parent)
        ]
        if any(base is not None and base.name == own for base in map(protocol_base, ancestors)):
            self._raise_error(f"Protocol '{protocol.name}' extends itself", node, code="E0386")
        protocol.associated_types = self._own_associated_types(protocol)
        origins: dict[str, SemanticType] = {}
        for parent in protocol.parents or ():
            symbol = self._protocol_symbol(protocol_base(parent).name)  # type: ignore[union-attr]
            if symbol.type.name == qualified_codegen_name(self._module_namespace, symbol.name):
                if id(symbol.declaration) not in self._declared_protocols:
                    self._declare_protocol(symbol.declaration, symbol)
            bindings = protocol_bindings(parent)
            protocol.associated_types += tuple(
                name
                for name in symbol.associated_types
                if name not in protocol.associated_types and name not in bindings
            )
            for table in ("attributes", "methods"):
                for name, member in getattr(symbol, table).items():
                    inherited = replace(member, type=substitute_type(member.type, bindings)) if bindings else member
                    self._check_same_requirement(protocol, name, inherited, node, f"'{parent}'", origins)
                    origins.setdefault(name, parent)
                    known = getattr(protocol, table).setdefault(name, inherited)
                    if _is_pure(inherited) and not _is_pure(known):
                        # A type that fits both parents has a pure method.
                        getattr(protocol, table)[name] = inherited

    @staticmethod
    def _own_associated_types(protocol: ProtocolSymbol) -> tuple[str, ...]:
        return tuple(
            member.value.name
            for member in getattr(protocol.declaration, "children", ())
            if member.type == ASTType.PROTOCOL_ASSOCIATED_TYPE
        )

    def _check_same_requirement(
        self: Any,
        protocol: ProtocolSymbol,
        name: str,
        member: object,
        node: ASTNode,
        source: str,
        origins: dict[str, SemanticType] | None = None,
    ) -> None:
        """A protocol can name an inherited member again, but not with another meaning. It can also ask for `pure`."""
        previous = protocol.methods.get(name) or protocol.attributes.get(name)
        if previous is None:
            return
        same_kind = _member_kind(previous) == _member_kind(member)
        if same_kind and _without_purity(previous) == _without_purity(member):
            return
        first = f"'{origins[name]}'" if origins and name in origins else "a parent"
        self._raise_error(
            f"Protocol '{protocol.name}' gets two different requirements named '{name}'",
            node,
            code="E0386",
            note=f"{first} has a {_member_kind(previous)} {self._requirement_text(previous)}, and {source} has a "
            f"{_member_kind(member)} {self._requirement_text(member)}",
            help="A type could never have both. Rename one of them",
        )

    @staticmethod
    def _requirement_text(member: Any) -> str:
        if not _is_method(member):
            return f"{member.name}: {member.type}"
        parameters = ", ".join(
            name if name == "self" else f"{name}: {kind}"
            for name, kind in zip(member.type.parameter_names, member.type.parameters, strict=True)
        )
        effects = f" & {{{', '.join(sorted(member.type.effects))}}}" if member.type.effects else ""
        return f"{member.name}({parameters}) -> {member.type.returns}{effects}"

    # Static requirements.

    def _has_static_requirement(self: Any, protocol: ProtocolSymbol) -> bool:
        """Report whether a protocol, or one that it extends, requires a static method."""
        for kind in self._protocol_closure(protocol.type):
            symbol = self._protocol_symbol(protocol_base(kind).name)  # type: ignore[union-attr]
            if any(
                member.type == ASTType.PROTOCOL_METHOD and member.value.is_static
                for member in getattr(symbol.declaration, "children", ())
            ):
                return True
        return False

    def _reject_static_protocol_value(self: Any, symbol: object, node: ASTNode | None) -> None:
        if isinstance(symbol, ProtocolSymbol) and self._has_static_requirement(symbol):
            self._raise_error(
                f"Protocol '{symbol.name}' has a static method, so it can only be a bound",
                node,
                code="E0386",
                note="A value does not carry the type that the static method is called on",
                help=f"Use a type parameter: [T: {symbol.name}]",
            )

    def _reject_static_protocol_types(self: Any, kinds: tuple[SemanticType, ...], node: ASTNode) -> None:
        for kind in kinds:
            if (base := protocol_base(kind)) is not None:
                self._reject_static_protocol_value(self._protocol_symbol(base.name), node)

    # Bounds.

    def _bound_symbol(self: Any, bound: str | ASTNode | None) -> ProtocolSymbol | None:
        """Return the protocol of a bound declared in the current module."""
        if not isinstance(bound, ASTNode):
            symbol = self._type_named(bound) if bound else None
            return symbol if isinstance(symbol, ProtocolSymbol) else None
        base = protocol_base(self._bound_type(bound))
        return self._protocol_symbol(base.name) if base is not None else None

    def _bound_type(self: Any, bound: str | ASTNode | None) -> SemanticType:
        """Resolve a bound. It is resolved once, in the scope that declares it, so another module can use it."""
        if not isinstance(bound, ASTNode):
            return self._annotation_type(None, bound)
        known = bound.metadata.get("bound_type")
        if known is not None:
            return known
        if bound.type == ASTType.BOUND_LIST:
            kind: SemanticType = self._bound_list_symbol(bound).type
        elif bound.type == ASTType.IDENTIFIER:
            symbol = self._type_named(str(bound.value))
            if isinstance(symbol, ProtocolSymbol) and symbol.type_parameters:
                self._raise_error(
                    f"Generic protocol bound '{symbol.name}' expects {len(symbol.type_parameters)} argument(s), got 0",
                    bound,
                    code="E0372",
                )
            kind = symbol.type if symbol is not None else self._annotation_type(bound.value)
        else:
            bound.metadata["is_bound"] = True
            kind = self._type_from_ast(bound)
        if not self._contains_unknown(kind):
            bound.metadata["bound_type"] = kind
        return kind

    def _bound_list_symbol(self: Any, node: ASTNode) -> ProtocolSymbol:
        """Return the unnamed protocol that extends every bound of `A & B`; a module has one for each set."""
        parents: list[SemanticType] = []
        for child in node.children:
            kind = self._bound_type(child)
            if isinstance(kind, UnknownType):
                self._raise_error(f"Unknown protocol bound '{type_text(child)}'", child, code="E0361")
            if protocol_base(kind) is None or is_row_type(kind):
                self._raise_error(f"Type bound '{type_text(child)}' is not a protocol", child, code="E0372")
            if kind in parents:
                if ADDED_BOUND in child.metadata:
                    continue
                self._raise_error(f"Bound '{type_text(child)}' is repeated", child, code="E0386")
            parents.append(kind)
        if len(parents) == 1:
            return self._protocol_symbol(parents[0].name)  # The added one alone, which has no arguments.
        root = self.current_scope
        while root.enclosing_scope is not None:
            root = root.enclosing_scope
        name = " & ".join(map(str, parents))
        symbol = root.symbols.get(name)
        if isinstance(symbol, ProtocolSymbol):
            return symbol
        qualified = qualified_codegen_name(self._module_namespace, name)
        symbol = ProtocolSymbol(name, ProtocolType(qualified), declaration=node, parents=tuple(parents))
        symbol.codegen_name = qualified
        root.define(name, symbol)
        if self._protocols_declared:
            self._inherit_protocol_members(symbol, node)
        return symbol

    def _declare_bound_lists(self: Any) -> None:
        """Give the bounds that were resolved before the protocols had members the members they join."""
        self._protocols_declared = True
        for symbol in list(self.current_scope.symbols.values()):
            if is_bound_list(symbol):
                try:
                    self._inherit_protocol_members(symbol, symbol.declaration)
                except SemanticError as error:
                    self.diagnostics.append(error)

    def _required_protocols(self: Any, kind: SemanticType) -> Iterator[SemanticType]:
        """Split a bound into the protocols that the source names."""
        base = protocol_base(kind)
        symbol = self._protocol_symbol(base.name) if base is not None else None
        if is_bound_list(symbol):
            yield from symbol.parents  # type: ignore[union-attr]
        else:
            yield kind

    def _bound_covers(self: Any, source: SemanticType | None, target: SemanticType) -> bool:
        """Report whether every type that satisfies one bound also satisfies another."""
        if source is None or protocol_base(source) is None:
            return False
        provided = self._protocol_closure(source)
        return all(
            required in provided or any(_narrows(protocol, required) for protocol in provided)
            for required in self._required_protocols(target)
        )
