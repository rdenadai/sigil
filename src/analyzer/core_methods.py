"""The methods of the core protocols that a class declares, as the analyzer and code generation read them."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.analyzer.types import BOOL, INT32, INT64, FunctionType, GenericType, SemanticType, TypeParameterType

# How to declare each method.
SIGNATURES = {
    "equals": "fn equals(self, other: Self) -> bool",
    "hash": "fn hash(self) -> int64",
    "compare": "fn compare(self, other: Self) -> int32",
}
RETURNS = {"equals": BOOL, "hash": INT64, "compare": INT32}
# The methods that take a second value.
TAKE_TWO = {"equals", "compare"}


def method_root(symbol: ClassSymbol, name: str) -> ClassSymbol | None:
    """Return the class that introduces a method in a hierarchy. An override keeps the signature that it gives."""
    roots = symbol.method_roots(name)
    return roots[0] if roots else None


def core_method_root(symbol: ClassSymbol, name: str) -> ClassSymbol | None:
    """Return the class that introduces a core method, or None when the class has none or another signature."""
    root = method_root(symbol, name)
    return root if root is not None and _is_core_method(root, root.methods[name]) else None


def equality_root(symbol: ClassSymbol) -> ClassSymbol | None:
    """Return the class whose objects a class compares with, or None when it compares identity.

    Two objects compare by their `equals` when both have the same root, whatever type the program sees them through.
    """
    return core_method_root(symbol, "equals")


def _is_core_method(owner: ClassSymbol, method: FunctionSymbol) -> bool:
    signature = method.type
    if method.is_static or method.type_parameters or not isinstance(signature, FunctionType) or signature.effects:
        return False
    # An instance method may leave `self` implicit.
    explicit = 1 if signature.parameter_names[:1] == ("self",) else 0
    itself: SemanticType = owner.type
    if owner.type_parameters:
        itself = GenericType(owner.type, tuple(TypeParameterType(name) for name in owner.type_parameters))
    operands = (itself,) if method.name in TAKE_TWO else ()
    return (
        signature.parameters[explicit:] == operands
        and signature.returns == RETURNS[method.name]
        and not any(default is not None for default in signature.defaults)
    )


def core_signature(method: FunctionSymbol | None) -> bool:
    """Tell whether a protocol requires a core method as the core protocol does."""
    signature = method.type if method is not None else None
    given = (TypeParameterType("Self"),) if method is not None and method.name in TAKE_TWO else ()
    return (
        isinstance(signature, FunctionType)
        and signature.parameters[1:] == given
        and signature.returns == RETURNS.get(method.name if method is not None else "")
    )


def core_methods(symbols: Iterable[object]) -> set[str]:
    """Return the names of the core methods that the operations on objects of some classes run."""
    return {name for symbol in symbols if isinstance(symbol, ClassSymbol) for name in _methods_of(symbol)}


def _methods_of(symbol: ClassSymbol) -> Iterator[str]:
    if symbol.method_roots("to_string"):
        yield "to_string"
    if equality_root(symbol) is not None:
        yield "equals"
        if core_method_root(symbol, "hash") is not None:
            yield "hash"
    if core_method_root(symbol, "compare") is not None:
        yield "compare"
