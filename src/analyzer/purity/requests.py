"""Collect, while a module is analyzed, the promises of purity that the check of the whole program has to verify."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from typing import Any

from src.analyzer.conversions import COLLECTION_LITERALS
from src.analyzer.purity.facts import signature_of
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.type_system.bounds import protocol_base
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    PrimitiveType,
    ProtocolType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType

# Statements that store the value of their last child.
_STORES = frozenset(
    {
        ASTType.VARIABLE_DECLARATION,
        ASTType.CONSTANT_DECLARATION,
        ASTType.ASSIGNMENT_EXPRESSION,
        ASTType.RETURN_STATEMENT,
        ASTType.CLASS_ATTRIBUTE,
        ASTType.NAMED_ARGUMENT,
    }
)


@dataclass(frozen=True, slots=True)
class PureFunction:
    """A function declared pure, and the function of the module that contains it, if it is a local one."""

    function: Any
    node: ASTNode
    owner: Any


@dataclass(frozen=True, slots=True)
class PureValue:
    """A function value that a `Callable[...] & {}` receives."""

    node: ASTNode
    owner: Any


@dataclass(frozen=True, slots=True)
class PureTarget:
    """A function whose decorator takes a `Callable[...] & {}`."""

    function: Any
    node: ASTNode
    owner: Any


@dataclass(frozen=True, slots=True)
class PureWitness:
    """A type whose method stands for a pure method of a protocol."""

    # The class, or None for a type whose methods the compiler writes.
    owner: ClassSymbol | None
    # The class with its type arguments, whose methods the class calls.
    kind: SemanticType
    protocol: ProtocolSymbol
    node: ASTNode


def without_promise(kind: SemanticType) -> SemanticType:
    """The type with the `& {}` of the function values that it holds removed."""
    if kind.wide is not None:
        return kind
    if isinstance(kind, FunctionType):
        return replace(kind, pure=False)
    if isinstance(kind, OptionType):
        return OptionType(without_promise(kind.inner))
    if isinstance(kind, ResultType):
        return ResultType(without_promise(kind.success), without_promise(kind.error))
    if isinstance(kind, UnionType):
        return UnionType(tuple(map(without_promise, kind.members)))
    if isinstance(kind, TupleType):
        return TupleType(tuple(map(without_promise, kind.elements)), kind.variadic)
    return kind


def _forgets_promise(target: SemanticType, value: SemanticType) -> bool:
    """Whether another name for the same collection could store a function that is not pure."""
    pairs: list[tuple[SemanticType, SemanticType]] = []
    if isinstance(target, (CollectionType, ArrayType)) and isinstance(value, (CollectionType, ArrayType)):
        pairs = [(target.element, value.element)]
    elif isinstance(target, MapType) and isinstance(value, MapType):
        pairs = [(target.value, value.value)]
    return any(
        isinstance(wanted, FunctionType) and isinstance(kept, FunctionType) and kept.pure and not wanted.pure
        for wanted, kept in pairs
    )


class PurityRequestMixin:
    def _is_assignable(self: Any, target: SemanticType, value: SemanticType, node: ASTNode | None = None) -> bool:
        assignable = super()._is_assignable(target, value, node)  # type: ignore[misc]
        if assignable:
            base = target.base if isinstance(target, GenericType) else target
            if isinstance(base, ProtocolType) and node is not None:
                self._request_witness(base, value, node)
            elif isinstance(target, (CollectionType, ArrayType, MapType)) and _forgets_promise(target, value):
                return node is not None and self._stored_value(node).type in COLLECTION_LITERALS
            return True
        if node is None:
            return False
        open_target = without_promise(target)
        if open_target == target or not super()._is_assignable(open_target, value, node):  # type: ignore[misc]
            return False
        for value_node in self._written_functions(self._stored_value(node)):
            self._pure_values.append(PureValue(value_node, self._outer_function()))
        return True

    def _written_functions(self: Any, node: ASTNode) -> list[ASTNode]:
        """The functions in a collection literal, one by one, or the value itself when it holds them in another way.

        A literal that is stored in an object shares its elements with what others can store there, and these are
        checked where they are stored.
        """
        if node.type not in COLLECTION_LITERALS:
            return [node]
        found: list[ASTNode] = []
        for child in node.children:
            for part in child.children if child.type == ASTType.MAP_ENTRY else (child,):
                kind = self._node_type(part)
                if part.type == ASTType.SPREAD_EXPRESSION:
                    kind = getattr(self._node_type(part.children[0]), "element", None)
                if part.type in COLLECTION_LITERALS:
                    found += self._written_functions(part)
                elif isinstance(kind, FunctionType):
                    if not kind.pure and part.type == ASTType.SPREAD_EXPRESSION:
                        return [node]
                    found += [] if kind.pure else [part]
                elif not isinstance(kind, PrimitiveType):
                    return [node]
        return found or [node]

    def _validate_type_parameter_bounds(
        self: Any, symbol: Any, bindings: dict[str, SemanticType], node: ASTNode
    ) -> None:
        super()._validate_type_parameter_bounds(symbol, bindings, node)  # type: ignore[misc]
        parameters = getattr(symbol, "type_parameters", ())
        for name, bound in zip(parameters, getattr(symbol, "type_parameter_bounds", ()), strict=False):
            if bound is not None and name in bindings:
                protocol = protocol_base(self._bound_protocol(bound, node, symbol))
                # A base class with type arguments is read before the protocols have their methods.
                self._check_when_declared(partial(self._request_witness, protocol, bindings[name], node))

    def _request_witness(self: Any, target: ProtocolType, value: SemanticType, node: ASTNode) -> None:
        kind = value.base if isinstance(value, GenericType) else value
        if isinstance(kind, (TypeParameterType, UnknownType)):
            return
        protocol = self.current_scope.lookup(target.name) or self._lookup_symbol_by_codegen_name(target.name)
        if isinstance(protocol, ProtocolSymbol) and any(
            signature_of(method).pure for method in protocol.methods.values()
        ):
            symbol = self._type_symbol(kind) if isinstance(kind, ClassType) else None
            owner = symbol if isinstance(symbol, ClassSymbol) else None
            self._pure_witnesses.append(PureWitness(owner, value, protocol, node))

    def _request_pure_target(self: Any, target: ASTNode, wrapper: ASTNode, *, innermost: bool) -> None:
        if not innermost:
            self._raise_error(
                f"This decorator needs a pure function, and the one under it returns a function for "
                f"'{target.value.name}' that is not declared pure",
                wrapper.value,
                TypeMismatchError,
                code="E0393",
                help="Declare that the decorator returns `(Callable[...] & {})`",
            )
        self._pure_targets.append(PureTarget(target.value, wrapper.value, self._outer_function()))

    @staticmethod
    def _stored_value(node: ASTNode) -> ASTNode:
        while node.type in _STORES and node.children:
            node = node.children[-1]
        return node

    def _outer_function(self: Any) -> Any:
        return self._function_body_stack[0].value if self._function_body_stack else None

    def _require_pure(self: Any, function: Any, node: ASTNode) -> None:
        self._pure_functions.append(PureFunction(function, node, self._outer_function()))

    def _analyze_function_body(self: Any, node: ASTNode) -> None:
        if node.value.is_pure:
            self._pure_functions.append(PureFunction(node.value, node, self._outer_function()))
        super()._analyze_function_body(node)  # type: ignore[misc]

    def _visit_LambdaExpression(self: Any, node: ASTNode) -> ASTNode:
        visited = super()._visit_LambdaExpression(node)  # type: ignore[misc]
        if node.value.is_pure:
            self._pure_functions.append(PureFunction(node.value, node, self._outer_function()))
        return visited

    def _declare_method(self: Any, node: ASTNode, class_symbol: ClassSymbol) -> None:
        # An abstract method has no body to visit, but its overrides must keep its promise.
        self._declares_pure_methods = self._declares_pure_methods or node.value.fn.is_pure
        super()._declare_method(node, class_symbol)  # type: ignore[misc]

    @property
    def uses_purity(self: Any) -> bool:
        return self._declares_pure_methods or any(
            (self._pure_functions, self._pure_values, self._pure_targets, self._pure_witnesses)
        )


__all__ = ["PureFunction", "PureTarget", "PureValue", "PureWitness", "PurityRequestMixin"]
