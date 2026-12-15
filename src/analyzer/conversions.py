"""Implicit conversions that build new storage.

Containers store their elements inline, so a ``list[int32]`` cannot be read as
a ``list[int64]``. Where a value meets a wider declared type, the analyzer turns
the expression into an explicit conversion and code generation copies it.
"""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.types import (
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    ArrayType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    can_assign,
)
from src.parser.schema import ASTNode, ASTType


_SCALARS = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64}
_NUMBER_LITERALS = {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}
_ELEMENT_OPERATIONS = {
    "array.contains",
    "array.set",
    "list.append",
    "map.contains",
    "map.get",
    "map.set",
    "set.contains",
}


def stores_elements(operation: str) -> bool:
    """Report whether a container operation reads its arguments from element slots."""
    return operation in _ELEMENT_OPERATIONS


def _widens_scalar(target: SemanticType, source: SemanticType) -> bool:
    while isinstance(target, OptionType):
        target = target.inner
        source = source.inner if isinstance(source, OptionType) else source
    return target != source and target in _SCALARS and source in _SCALARS and can_assign(target, source)


def _same_storage(target: SemanticType, source: SemanticType) -> bool:
    """Compare element types, ignoring names that a callable type may carry."""
    if isinstance(target, FunctionType) and isinstance(source, FunctionType):
        return True
    return target == source


def requires_storage_conversion(target: SemanticType, source: SemanticType) -> bool:
    """Report whether an assignable source must be copied into the target's storage."""
    if target == source:
        return False
    if isinstance(target, OptionType):
        return requires_storage_conversion(target.inner, source.inner if isinstance(source, OptionType) else source)
    if isinstance(source, UnionType):
        return any(requires_storage_conversion(target, member) for member in source.members)
    if isinstance(target, UnionType):
        if source in target.members:
            return False
        member = next((member for member in target.members if can_assign(member, source)), None)
        return member is not None and requires_storage_conversion(member, source)
    if isinstance(target, ResultType) and isinstance(source, ResultType):
        return requires_storage_conversion(target.success, source.success) or requires_storage_conversion(
            target.error, source.error
        )
    if isinstance(target, TupleType) and isinstance(source, TupleType):
        if target.variadic and source.variadic:
            return not _same_storage(target.elements[0], source.elements[0])
        expected = target.elements[:1] * len(source.elements) if target.variadic else target.elements
        return any(
            requires_storage_conversion(element, actual)
            for element, actual in zip(expected, source.elements, strict=False)
        )
    if isinstance(target, MapType) and isinstance(source, MapType):
        return not (_same_storage(target.key, source.key) and _same_storage(target.value, source.value))
    if isinstance(target, CollectionType) and isinstance(source, CollectionType):
        return not _same_storage(target.element, source.element)
    if isinstance(target, ArrayType) and isinstance(source, ArrayType):
        return not _same_storage(target.element, source.element)
    return (
        isinstance(target, GenericType)
        and isinstance(source, GenericType)
        and isinstance(target.base, RecordType)
        and target.base == source.base
    )


class ConversionAnalyzerMixin(AnalyzerBase):
    """Rewrites expressions whose storage does not match their declared type."""

    def _convert_storage(self, node: ASTNode, target: SemanticType, *, element: bool = False) -> None:
        """Convert ``node`` in place, so that every reference to it sees the converted value.

        ``element`` marks a value written to a container slot. Scalars are widened
        there too, because no later stage does it.
        """
        literal_target = target
        while isinstance(literal_target, OptionType):
            literal_target = literal_target.inner
        if node.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL, ASTType.ARRAY_LITERAL}:
            if isinstance(literal_target, (CollectionType, ArrayType)):
                for child in node.children:
                    if child.type != ASTType.SPREAD_EXPRESSION:
                        self._convert_storage(child, literal_target.element, element=True)
            return
        if node.type == ASTType.MAP_LITERAL:
            if isinstance(literal_target, MapType):
                for entry in node.children:
                    self._convert_storage(entry.children[0], literal_target.key, element=True)
                    self._convert_storage(entry.children[1], literal_target.value, element=True)
            return
        if node.type == ASTType.TUPLE_LITERAL:
            if isinstance(literal_target, TupleType):
                expected = (
                    literal_target.elements[:1] * len(node.children)
                    if literal_target.variadic
                    else literal_target.elements
                )
                for child, kind in zip(node.children, expected, strict=False):
                    self._convert_storage(child, kind, element=True)
            return
        source = self._node_type(node)
        if source == target:
            return
        if not requires_storage_conversion(target, source) and not (
            element and _widens_scalar(target, source) and node.type not in _NUMBER_LITERALS
        ):
            return
        if self._contains_unknown(source) or self._contains_unknown(target):
            return
        if not node.metadata.get("implicit_conversion"):
            operand = ASTNode(node.type, node.value, node.children, node.token, node.metadata)
            self._record_type(operand, source)
            node.type = ASTType.CAST_EXPRESSION
            node.value = None
            node.children = [operand]
            node.metadata = {"implicit_conversion": True}
        self._record_type(node, target)

    def _restore_converted_operand(self, node: ASTNode) -> None:
        """Undo a conversion before the expression is analyzed again."""
        operand = node.children[0]
        node.type, node.value, node.children = operand.type, operand.value, operand.children
        node.metadata = operand.metadata


__all__ = ["ConversionAnalyzerMixin", "requires_storage_conversion", "stores_elements"]
