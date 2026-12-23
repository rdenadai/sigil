"""Type arguments that a plain value decides when it is given for an `Option[T]`."""

from __future__ import annotations

from collections.abc import Iterable

from src.analyzer.open_types import is_open
from src.analyzer.schema import SemanticError
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    NONE,
    ArrayType,
    CollectionType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.parser.schema import ASTNode


class PresentValueAnalyzerMixin:
    """Infers `T` from the values that no other rule could use."""

    def _infer_from_present_values(
        self,
        values: Iterable[tuple[SemanticType, SemanticType]],
        names: Iterable[str],
        bindings: dict[str, SemanticType],
        node: ASTNode,
    ) -> None:
        """Bind the ``names`` that are still open from pairs of a declared type and the type of its value.

        A plain value also converts to an `Option` of a wider type, so every other source of `T` comes first.
        """
        missing = {name for name in names if name not in bindings or is_open(bindings[name])}
        if not missing:
            return
        found: dict[str, SemanticType] = {}
        for declared, actual in values:
            if missing.isdisjoint(_parameters(declared)):
                continue
            self._infer_type_arguments(*_present(declared, actual), found, node)  # type: ignore[attr-defined]
        for name in missing & found.keys():
            if not isinstance(found[name], TypeParameterType) or found[name].name != name:
                bindings[name] = found[name]

    def _infer_hints_from_present_values(
        self,
        values: Iterable[tuple[SemanticType, SemanticType]],
        names: Iterable[str],
        hints: dict[str, SemanticType],
        node: ASTNode,
    ) -> None:
        """Do the same for the arguments seen before a lambda, whose errors the whole call reports later."""
        try:
            self._infer_from_present_values(values, names, hints, node)
        except SemanticError:
            return


def _parameters(kind: SemanticType) -> set[str]:
    return {part.name for part in component_types(kind) if isinstance(part, TypeParameterType)}


def _present(declared: SemanticType, actual: SemanticType) -> tuple[SemanticType, SemanticType]:
    """Take each `Option` off ``declared`` where ``actual`` holds the value itself."""
    if isinstance(declared, OptionType) and not isinstance(actual, OptionType):
        if isinstance(actual, UnionType) and NONE in actual.members:
            # The elements of `[1, None]`, before the declared Option joins them.
            others = tuple(member for member in actual.members if member != NONE)
            actual = others[0] if len(others) == 1 else UnionType(others)
        return (declared, actual) if actual == NONE else _present(declared.inner, actual)
    if isinstance(declared, CollectionType) and isinstance(actual, CollectionType):
        kind, other = declared.name.split("[", 1)[0], actual.name.split("[", 1)[0]
        element, value = _present(declared.element, actual.element)
        return CollectionType(kind, element), CollectionType(other, value)
    if isinstance(declared, ArrayType) and isinstance(actual, ArrayType):
        element, value = _present(declared.element, actual.element)
        return ArrayType(element, declared.length), ArrayType(value, actual.length)
    if isinstance(declared, MapType) and isinstance(actual, MapType):
        keys, values = _present(declared.key, actual.key), _present(declared.value, actual.value)
        return MapType(keys[0], values[0]), MapType(keys[1], values[1])
    if isinstance(declared, TupleType) and isinstance(actual, TupleType):
        if len(declared.elements) == len(actual.elements):
            pairs = [_present(*pair) for pair in zip(declared.elements, actual.elements, strict=True)]
            left, right = (tuple(side) for side in zip(*pairs, strict=True)) if pairs else ((), ())
            return TupleType(left, declared.variadic), TupleType(right, actual.variadic)
    return declared, actual


__all__ = ["PresentValueAnalyzerMixin"]
