"""Semantic analysis for the methods that the compiler provides on builtin types."""

from __future__ import annotations

from typing import Any

from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import VariableSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    PrimitiveType,
    RecordType,
    SemanticType,
    TypeParameterType,
    is_c_pointer,
)
from src.parser.schema import ASTNode, ASTType

# Element types that `list.sort` orders, at the positions that src/runtime/lists.c gives them.
SORTABLE_ELEMENTS = (BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, CHAR, STRING)
MUTATING_METHODS = {"add", "append", "clear", "insert", "pop", "remove", "reverse", "set", "sort"}


def _methods(owner: str, **signatures: tuple[dict[str, SemanticType], SemanticType]) -> dict[str, FunctionType]:
    return {
        name: FunctionType(f"{owner}.{name}", tuple(parameters.values()), returns, parameter_names=tuple(parameters))
        for name, (parameters, returns) in signatures.items()
    }


_STRING_METHODS = _methods(
    "string",
    contains=({"text": STRING}, BOOL),
    starts_with=({"text": STRING}, BOOL),
    ends_with=({"text": STRING}, BOOL),
    find=({"text": STRING}, OptionType(INT64)),
    split=({"separator": STRING}, CollectionType("list", STRING)),
    replace=({"old": STRING, "new": STRING}, STRING),
    trim=({}, STRING),
    join=({"parts": CollectionType("list", STRING)}, STRING),
    len=({}, INT64),
)


def has_builtin_methods(receiver: object) -> bool:
    """Report whether the compiler provides the methods of a type."""
    return receiver == STRING or isinstance(receiver, (ArrayType, CollectionType, MapType)) or is_c_pointer(receiver)


def builtin_methods(receiver: SemanticType) -> tuple[str, dict[str, FunctionType]] | None:
    """Return what to call a builtin receiver in errors and the signatures of its methods."""
    if receiver == STRING:
        return "string", _STRING_METHODS
    if is_c_pointer(receiver):
        return str(receiver), _methods("pointer", is_null=({}, BOOL))
    if isinstance(receiver, MapType):
        key, value = receiver.key, receiver.value
        return "map", _methods(
            "map",
            get=({"key": key, "default": value}, value),
            set=({"key": key, "value": value}, NONE),
            contains=({"key": key}, BOOL),
            remove=({"key": key}, OptionType(value)),
            keys=({}, CollectionType("list", key)),
            values=({}, CollectionType("list", value)),
            len=({}, INT64),
            clear=({}, NONE),
        )
    if isinstance(receiver, ArrayType):
        element = receiver.element
        return "array", _methods(
            "array",
            contains=({"value": element}, BOOL),
            get=({"index": INT64}, element),
            set=({"index": INT64, "value": element}, NONE),
            len=({}, INT64),
        )
    if isinstance(receiver, CollectionType):
        element = receiver.element
        length = _methods("collection", len=({}, INT64))
        if receiver.name.startswith("set["):
            return "collection", length | _methods(
                "set",
                contains=({"value": element}, BOOL),
                add=({"value": element}, BOOL),
                remove=({"value": element}, BOOL),
                clear=({}, NONE),
            )
        return "collection", length | _methods(
            "list",
            append=({"value": element}, NONE),
            get=({"index": INT64}, element),
            set=({"index": INT64, "value": element}, NONE),
            insert=({"index": INT64, "value": element}, NONE),
            remove=({"index": INT64}, element),
            pop=({}, OptionType(element)),
            contains=({"value": element}, BOOL),
            sort=({}, NONE),
            reverse=({}, NONE),
            clear=({}, NONE),
        )
    return None


class BuiltinMemberAnalyzerMixin:
    """Resolve the methods of arrays, lists, sets, maps, and strings."""

    def _visit_builtin_member(
        self: Any, node: ASTNode, receiver: object, receiver_type: SemanticType
    ) -> ASTNode | None:
        """Analyze a method call on a builtin type, or return None for any other receiver."""
        builtin = builtin_methods(receiver_type) if node.children else None
        if builtin is None:
            return None
        owner, methods = builtin
        member = node.children[0]
        signature = methods.get(str(member.value)) if member.type == ASTType.CALL_EXPRESSION else None
        if signature is None:
            return self._raise_error(f"Unknown {owner} member '{member.value}'", member)
        self._visit_member_arguments(member, dict(zip(signature.parameter_names, signature.parameters, strict=True)))
        if isinstance(receiver_type, (ArrayType, CollectionType)) and signature.name in {
            "array.contains",
            "list.contains",
            "list.sort",
        }:
            if isinstance(receiver_type.element, TypeParameterType):
                member.metadata["deferred_element_check"] = signature.name, receiver_type.element
            else:
                self._check_member_element(signature.name, receiver_type.element, member)
        source = node.metadata.get("receiver_symbol", receiver)
        if member.value in MUTATING_METHODS and isinstance(source, VariableSymbol) and source.is_const:
            kind = str(receiver_type).partition("[")[0]
            self._raise_error(f"Cannot mutate constant {kind} '{source.name}'", node)
        if signature.parameters or any(child.type == ASTType.SPREAD_EXPRESSION for child in member.children):
            self._check_call(member, signature, bound=False)
        elif member.children:
            self._raise_error(f"{signature.name} expects no arguments", member, code="E0306")
        member.metadata["builtin_member"] = signature.name
        self._record_type(member, signature.returns)
        self._record_type(node, signature.returns)
        return node

    def _check_member_element(self: Any, method: str, element: SemanticType, node: ASTNode) -> None:
        record = isinstance(element.base if isinstance(element, GenericType) else element, RecordType)
        supported = (
            element in SORTABLE_ELEMENTS
            if method == "list.sort"
            else isinstance(element, (PrimitiveType, ClassType)) or record or is_protocol_value(element)
        )
        if not supported:
            self._raise_error(f"{method} does not support element type {element}", node, TypeMismatchError)

    def _visit_member_arguments(self: Any, member: ASTNode, kinds: dict[str, SemanticType]) -> None:
        """Visit the arguments of a collection member with the types it stores."""
        ordered = tuple(kinds.values())
        for index, child in enumerate(member.children):
            if child.type == ASTType.NAMED_ARGUMENT:
                self._visit_declared(child, kinds.get(str(child.value)))
            else:
                self._visit_declared(child, ordered[index] if index < len(ordered) else None)
