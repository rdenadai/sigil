"""The parts of a `comptime` value that enter a type with refinements, as the elements of a written literal do."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import cycle, islice, repeat
from typing import Any

from src.analyzer.contracts.folding import constant
from src.analyzer.type_parts import holds_refinement
from src.analyzer.types import (
    INT8,
    INT32,
    INT64,
    TO_BASE,
    ArrayType,
    CollectionType,
    EnumType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    SemanticType,
    TupleType,
    UnionType,
    can_assign,
    substitute_type,
)
from src.comptime.values import VALUE, VALUE_TYPE, Value, integer_of, open_literal, set_value
from src.parser.schema import ASTNode

_INTEGERS = {INT8, INT32, INT64}


def _pairs(actual: SemanticType, target: SemanticType) -> list[tuple[SemanticType, SemanticType]] | None:
    """The types inside two types of the same form, or None for types that differ in more than what they hold."""
    if isinstance(actual, ArrayType) and isinstance(target, ArrayType):
        return [(actual.element, target.element)] if actual.length == target.length else None
    if isinstance(actual, MapType) and isinstance(target, MapType):
        return [(actual.key, target.key), (actual.value, target.value)]
    if isinstance(actual, CollectionType) and isinstance(target, CollectionType):
        same = actual.name.partition("[")[0] == target.name.partition("[")[0]
        return [(actual.element, target.element)] if same else None
    if isinstance(actual, OptionType) and isinstance(target, OptionType):
        return [(actual.inner, target.inner)]
    if isinstance(actual, TupleType) and isinstance(target, TupleType):
        if target.variadic:
            return [(element, target.elements[0]) for element in actual.elements]
        same = not actual.variadic and len(actual.elements) == len(target.elements)
        return list(zip(actual.elements, target.elements, strict=True)) if same else None
    if isinstance(actual, EnumType) and isinstance(target, EnumType):
        same = actual.symbol is target.symbol
    elif isinstance(actual, GenericType) and isinstance(target, GenericType):
        same = actual.base == target.base and isinstance(actual.base, RecordType)
    else:
        return None
    return list(zip(actual.arguments, target.arguments, strict=True)) if same else None


def _can_enter(actual: SemanticType, target: SemanticType) -> bool:
    """Whether some value of a type can enter another one, apart from the conditions of the refinements in it."""
    if can_assign(target, actual):
        return True
    if target.wide is not None:
        return can_assign(target.wide, actual) or target.wide in _INTEGERS and actual in _INTEGERS
    pairs = _pairs(actual, target)
    return pairs is not None and all(_can_enter(*pair) for pair in pairs)


def _holds(value: Value, kind: SemanticType, lengths: dict) -> bool:
    """Whether the conditions of a refinement are certainly true for an integer. This keeps a long table fast."""
    number = integer_of(value)
    if number is None or kind.wide is None or kind.wide.name != value.shape:
        return False
    values = {**lengths, "value": number}
    clauses = getattr(kind, "symbol").clauses
    return all(constant(clause.metadata["condition"], values) is True for clause in clauses)


class ComptimePartsMixin:
    def _enter_comptime_parts(self: Any, node: ASTNode, expected: SemanticType) -> bool:
        """Give a `comptime` value a type with refinements inside it. Return False when that is not the case."""
        actual = self._node_type(node)
        target = expected
        while isinstance(target, OptionType) and not isinstance(actual, OptionType):
            target = target.inner
        members = target.members if isinstance(target, UnionType) else (target,)
        found = next((kind for kind in members if holds_refinement(kind) and _can_enter(actual, kind)), None)
        if found is None or found.wide is not None:
            return False
        if VALUE_TYPE not in node.metadata:  # Only a build knows it.
            self._record_type(node, found)
            return True
        value = node.metadata[VALUE]
        literal, parts = open_literal(value, node.token)
        kinds = self._comptime_part_kinds(value, found, len(parts))
        unchecked = len(self.unchecked_literals)
        entered: set[tuple[Any, Any, str]] = set()
        lengths = self._known_lengths()
        waiting = []
        for part, kind in zip(parts, kinds, strict=True):
            data = part.metadata[VALUE]
            # The same number can be in a table many times.
            if isinstance(data.shape, str) and (key := (data.shape, data.value, kind.name)) in entered:
                waiting.append((part, kind))
                continue
            if isinstance(data.shape, str):
                entered.add(key)
                if _holds(data, kind, lengths):
                    waiting.append((part, kind))
                    continue
            self._enter_comptime_part(part, kind)
        # When every part has its value and its type, the literal that is there already is the same one.
        if len(self.unchecked_literals) != unchecked or substitute_type(found, TO_BASE) != actual:
            for part, kind in waiting:
                self._enter_comptime_part(part, kind)
            self._record_type(literal, found)
            node.children = [literal]
        self._record_type(node, found)
        return True

    def _enter_comptime_part(self: Any, part: ASTNode, kind: SemanticType) -> None:
        set_value(part, part.metadata[VALUE])
        self.visit(part)
        self._fit_refinement(part, kind)
        self._convert_storage(part, kind, element=True)

    def _comptime_part_kinds(self: Any, value: Value, target: SemanticType, count: int) -> Sequence[SemanticType]:
        """The type that each part of a value enters, in the order of `open_literal`."""
        if isinstance(target, (ArrayType, CollectionType)):
            return list(repeat(target.element, count))
        if isinstance(target, MapType):
            return list(islice(cycle((target.key, target.value)), count))
        if isinstance(target, TupleType):
            return target.elements * count if target.variadic else target.elements
        if isinstance(target, OptionType):
            return [target.inner] * count
        if isinstance(target, EnumType):
            name = list(target.symbol.variants)[value.value[0]]
            return list(target.fields(name).values())
        assert isinstance(target, GenericType)
        symbol = self._lookup_symbol_by_codegen_name(target.base.name)
        bindings = dict(zip(symbol.type_parameters, target.arguments, strict=True))
        return [substitute_type(field.type, bindings) for field in symbol.fields.values()]


__all__ = ["ComptimePartsMixin"]
