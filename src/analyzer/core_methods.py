"""The methods of the core protocols that a class declares, as the analyzer and code generation read them."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.analyzer.types import BOOL, INT32, INT64, STRING, FunctionType, GenericType, SemanticType, TypeParameterType

# How to declare each method.
SIGNATURES = {
    "equals": "fn equals(self, other: Self) -> bool",
    "hash": "fn hash(self) -> int64",
    "compare": "fn compare(self, other: Self) -> int32",
    "clone": "fn clone(self) -> Self",
}
# The protocol of each arithmetic method, and the operator that calls it.
ARITHMETIC = {
    "add": ("Addable", "a + b"),
    "subtract": ("Subtractable", "a - b"),
    "multiply": ("Multipliable", "a * b"),
    "divide": ("Divisible", "a / b"),
    "negate": ("Negatable", "-a"),
}
for _name in ARITHMETIC:
    SIGNATURES[_name] = f"fn {_name}(self{'' if _name == 'negate' else ', other: Self'}) -> Self"
_ITSELF = TypeParameterType("Self")
# `clone` and the arithmetic methods return the class that declares them.
RETURNS = {"equals": BOOL, "hash": INT64, "compare": INT32, "clone": _ITSELF, **dict.fromkeys(ARITHMETIC, _ITSELF)}
# The methods that take a second value.
TAKE_TWO = {"equals", "compare", *ARITHMETIC} - {"negate"}
_RUN_BY = {
    "equals": "a == b",
    "hash": "hash(x)",
    "compare": "a < b",
    "clone": "clone(x)",
    **{name: code for name, (_, code) in ARITHMETIC.items()},
}
# The methods that `@derive` can write.
DERIVED = {"to_string", "equals", "hash", "compare", "clone", "add", "subtract", "negate", "default"}
# A derived `clone` calls it to make an object from the copies of the fields. A program cannot write this name.
NEW_FROM_FIELDS = "$from_fields"


def method_root(symbol: ClassSymbol, name: str) -> ClassSymbol | None:
    """Return the class that introduces a method in a hierarchy. An override keeps the signature that it gives."""
    roots = symbol.method_roots(name)
    return roots[0] if roots else None


def core_method_root(symbol: ClassSymbol, name: str) -> ClassSymbol | None:
    """Return the class that introduces a core method, or None when the class has none or another signature."""
    root = method_root(symbol, name)
    return root if root is not None and is_core_method(root, root.methods[name]) else None


def equality_root(symbol: ClassSymbol) -> ClassSymbol | None:
    """Return the class whose objects a class compares with, or None when it compares identity.

    Two objects compare by their `equals` when both have the same root, whatever type the program sees them through.
    """
    return core_method_root(symbol, "equals")


def is_core_method(owner: ClassSymbol, method: FunctionSymbol) -> bool:
    signature = method.type
    if method.is_static or method.type_parameters or not isinstance(signature, FunctionType):
        return False
    if signature.effects and method.name not in ARITHMETIC:  # Only the code of a program calls those.
        return False
    # An instance method may leave `self` implicit.
    explicit = 1 if signature.parameter_names[:1] == ("self",) else 0
    itself: SemanticType = owner.type
    if owner.type_parameters:
        itself = GenericType(owner.type, tuple(TypeParameterType(name) for name in owner.type_parameters))
    operands = (itself,) if method.name in TAKE_TWO else ()
    return (
        signature.parameters[explicit:] == operands
        and signature.returns == (itself if RETURNS[method.name] == _ITSELF else RETURNS[method.name])
        and not any(default is not None for default in signature.defaults)
    )


def is_clone_override(owner: ClassSymbol | None, method: FunctionSymbol, inherited: FunctionSymbol) -> bool:
    """Tell whether a method is the `clone` of a class over that of a base: each returns its own class."""
    return (
        method.name == "clone"
        and owner is not None
        and is_core_method(owner, method)
        and any(
            base.methods.get("clone") is inherited and is_core_method(base, inherited)
            for base in owner.base_symbols.values()
        )
    )


def clones_as(symbol: ClassSymbol) -> ClassSymbol | None:
    """Return the class whose objects the `clone` of a class gives, or None when the class has no such method.

    Every class of a hierarchy declares its own, so the class itself is the only right answer.
    """
    if core_method_root(symbol, "clone") is None:
        return None
    owner = next(owner for owner in (symbol, *symbol.base_symbols.values()) if "clone" in owner.methods)
    returns = getattr(owner.methods["clone"].type, "returns", None)
    returned = returns.base if isinstance(returns, GenericType) else returns
    return next((item for item in (owner, *owner.base_symbols.values()) if item.type == returned), None)


def core_signature(method: FunctionSymbol | None) -> bool:
    """Tell whether a protocol requires a core method as the core protocol does."""
    signature = method.type if method is not None else None
    given = (_ITSELF,) if method is not None and method.name in TAKE_TWO else ()
    return (
        isinstance(signature, FunctionType)
        and signature.parameters[1:] == given
        and signature.returns == RETURNS.get(method.name if method is not None else "")
    )


def runs_by_itself(method: FunctionSymbol, core: bool) -> str | None:
    """Return the code that calls a method without naming it, or None. `core` tells whether its signature is core."""
    signature = method.type
    if method.name in _RUN_BY:
        return _RUN_BY[method.name] if core else None
    if not isinstance(signature, FunctionType) or method.is_static:
        return None
    count = len(signature.parameters) - (signature.parameter_names[:1] == ("self",))
    if method.name == "to_string" and signature.returns == STRING and count == 0:
        return "print(x)"
    return "x in values" if method.name == "contains" and signature.returns == BOOL and count == 1 else None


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
    for name in ("compare", "clone"):
        if core_method_root(symbol, name) is not None:
            yield name
