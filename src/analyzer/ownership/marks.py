"""Which calls end a value: functions and methods with `@finishes`, and natives of std."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from src.analyzer.standard import FINISHING_NATIVES
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol, ProtocolSymbol
from src.analyzer.types import FunctionType, GenericType, SemanticType
from src.parser.schema import ASTNode


def finished_parameter(symbol: object) -> str | None:
    """The name of the parameter that a call of this function ends; `self` for a method."""
    if not isinstance(symbol, FunctionSymbol):
        return None
    if symbol.native_intrinsic in FINISHING_NATIVES:
        return symbol.signature.parameter_names[0]
    declaration = symbol.declaration
    return declaration.metadata.get("finishes") if isinstance(declaration, ASTNode) else None


def finishes_object(owner: object, name: str) -> bool:
    """Whether a method ends its object. An override does what the method that it replaces does."""
    if isinstance(owner, ProtocolSymbol):
        return finished_parameter(owner.methods.get(name)) is not None
    if not isinstance(owner, ClassSymbol):
        return False
    return any(finished_parameter(base.methods.get(name)) for base in (owner, *owner.base_symbols.values()))


def type_symbol(home: Any, kind: SemanticType | None) -> object:
    name = getattr(kind.base if isinstance(kind, GenericType) else kind, "name", None)
    if not name:
        return None
    return home.current_scope.lookup(name) or home._lookup_symbol_by_codegen_name(name)


def finishing_methods(home: Any, kind: SemanticType) -> list[str]:
    owner = type_symbol(home, kind)
    if not isinstance(owner, (ClassSymbol, ProtocolSymbol)):
        return []
    bases = owner.base_symbols.values() if isinstance(owner, ClassSymbol) else ()
    names = (name for base in (owner, *bases) for name, method in base.methods.items() if finished_parameter(method))
    return list(dict.fromkeys(names))


def finishers(home: Any, kind: SemanticType) -> list[str]:
    """The methods and functions in reach that end a value of a type."""
    names = dict.fromkeys(finishing_methods(home, kind))
    for name, function in _functions(home):
        parameter = finished_parameter(function)
        if parameter is None or not isinstance(function.type, FunctionType):
            continue
        parameters = dict(zip(function.type.parameter_names, function.type.parameters, strict=False))
        if parameters.get(parameter) == kind:
            names[name] = None
    return list(names)


def _functions(home: Any) -> Iterator[tuple[str, FunctionSymbol]]:
    for name, symbol in home.current_scope.symbols.items():
        if isinstance(symbol, FunctionSymbol):
            yield name, symbol
        elif isinstance(symbol, ModuleSymbol):
            for member, function in symbol.members.items():
                if isinstance(function, FunctionSymbol):
                    yield f"{name}.{member}", function
