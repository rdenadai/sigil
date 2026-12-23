"""Find the fields that multiple inheritance moves away from their place in a base class.

An object has one header and one list of fields, whatever class its reference names. A single base is a prefix of
its subclass, so its fields keep their index. Only one of several bases can be that prefix: the fields of the others
are displaced, and code that knows the object only as such a base reads their offset from the class of the object.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.parser.schema import ASTType
from src.specialization.nodes import _walk_ast_nodes


@dataclass(frozen=True, slots=True)
class DisplacedFields:
    """The displaced fields of a program, or of one module that is compiled alone."""

    # By class: the fields that some subclass keeps at another index.
    classes: dict[str, frozenset[str]]
    # The entry of each field name in the offset table of a class; every module uses the same numbers.
    entries: dict[str, int]


def class_owners(symbol: ClassSymbol) -> tuple[ClassSymbol, ...]:
    """Return a class and its bases in method resolution order."""
    return (symbol, *symbol.base_symbols.values())


def has_several_bases(symbol: ClassSymbol) -> bool:
    """Tell whether a class, or one that it extends, has more than one base."""
    return len(symbol.mro) > 2 and any(len(owner.bases) > 1 for owner in class_owners(symbol))


def calls_super(method: FunctionSymbol) -> bool:
    """Tell whether a method that is dispatched on its object continues with `super`."""
    if method.name == "new" or method.is_static or method.is_abstract or method.type_parameters:
        return False
    return method.declaration is not None and any(
        node.type == ASTType.CLASS_MEMBER_ACCESS and node.value == "super"
        for node in _walk_ast_nodes({"body": [method.declaration]})
    )


def _field_indices(symbol: ClassSymbol) -> dict[str, int]:
    names = dict.fromkeys(name for owner in reversed(class_owners(symbol)) for name in owner.attributes)
    return {name: index for index, name in enumerate(names)}


def displaced_fields(symbols: Iterable[ClassSymbol]) -> DisplacedFields:
    classes: dict[str, set[str]] = {}
    for symbol in symbols:
        if not has_several_bases(symbol):
            continue
        indices = _field_indices(symbol)
        for base in class_owners(symbol)[1:]:
            moved = {name for name, index in _field_indices(base).items() if indices[name] != index}
            if moved:
                classes.setdefault(base.unique_name, set()).update(moved)
    names = sorted(set().union(*classes.values()))
    return DisplacedFields(
        {name: frozenset(fields) for name, fields in classes.items()},
        {name: index for index, name in enumerate(names)},
    )
