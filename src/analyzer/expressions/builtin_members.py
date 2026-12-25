"""Semantic analysis for the methods that the compiler provides on builtin types."""

from __future__ import annotations

from typing import Any

from src.analyzer.matrix.methods import MATRIX_LENGTH_HELP, matrix_methods
from src.analyzer.symbols import VariableSymbol
from src.analyzer.types import (
    BOOL,
    INT64,
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    FunctionType,
    MapType,
    MatrixType,
    OptionType,
    PointerType,
    SemanticType,
    TypeParameterType,
    is_c_pointer,
)
from src.parser.schema import ASTNode, ASTType

# Element types that `list.sort` orders, at the positions that src/runtime/lists.c gives them.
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
    return (
        receiver == STRING
        or isinstance(receiver, (ArrayType, CollectionType, MapType, MatrixType))
        or is_c_pointer(receiver)
    )


def builtin_methods(receiver: SemanticType) -> tuple[str, dict[str, FunctionType]] | None:
    """Return what to call a builtin receiver in errors and the signatures of its methods."""
    if receiver == STRING:
        return "string", _STRING_METHODS
    if isinstance(receiver, PointerType):
        target = receiver.target
        return str(receiver), _methods(
            "pointer",
            is_null=({}, BOOL),
            read=({}, target),
            write=({"value": target}, NONE),
            offset=({"count": INT64}, receiver),
        )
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
    if isinstance(receiver, MatrixType):
        return "matrix", matrix_methods(receiver)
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


def changes_receiver(receiver: SemanticType, method: object) -> bool:
    """Tell whether a method of a builtin type changes its value. `sort` of a matrix returns a copy."""
    return method in MUTATING_METHODS and not (method == "sort" and isinstance(receiver, MatrixType))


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
            return self._raise_error(
                f"Unknown {owner} member '{member.value}'",
                member,
                code="E0362",
                help=MATRIX_LENGTH_HELP if owner == "matrix" and member.value == "len" else None,
            )
        if signature.name == "map.contains":
            signature = self._map_contains_signature(member, receiver_type)
        if isinstance(receiver_type, MapType) and isinstance(receiver_type.value, OptionType):
            if signature.name == "map.get":
                self._add_absent_fallback(member)
        if signature.name in {"pointer.read", "pointer.write", "pointer.offset"}:
            self._check_pointer_access(member, receiver_type)
        if isinstance(receiver_type, MatrixType):
            signature = self._matrix_signature(member, receiver_type, signature)
        self._visit_member_arguments(member, dict(zip(signature.parameter_names, signature.parameters, strict=True)))
        if isinstance(receiver_type, MatrixType):
            self._check_matrix_arguments(node, member, receiver_type)
        if isinstance(receiver_type, (ArrayType, CollectionType)) and signature.name in {
            "array.contains",
            "list.contains",
        }:
            self._check_handle_comparison("in", receiver_type.element, receiver_type.element, member)
        if isinstance(receiver_type, CollectionType) and signature.name == "list.sort":
            element = receiver_type.element
            if isinstance(element, TypeParameterType) and self._order_problem(element) is not None:
                member.metadata["deferred_sorted_element"] = element
            else:
                self._check_sorted_element(element, member)
        source = node.metadata.get("receiver_symbol", receiver)
        if changes_receiver(receiver_type, member.value) and isinstance(source, VariableSymbol) and source.is_const:
            kind = str(receiver_type).partition("[")[0]
            self._raise_error(f"Cannot mutate constant {kind} '{source.name}'", node, code="E0366")
        if signature.parameters or any(child.type == ASTType.SPREAD_EXPRESSION for child in member.children):
            self._check_call(member, signature, bound=False)
        elif member.children:
            self._raise_error(f"{signature.name} expects no arguments", member, code="E0306")
        member.metadata["builtin_member"] = signature.name
        member.metadata["builtin_receiver"] = receiver_type
        self._record_type(member, signature.returns)
        self._record_type(node, signature.returns)
        return node

    def _check_sorted_element(self: Any, element: SemanticType, node: ASTNode) -> None:
        self._require_order(element, node, f"list.sort does not support element type {element}")

    def _visit_member_arguments(self: Any, member: ASTNode, kinds: dict[str, SemanticType]) -> None:
        """Visit the arguments of a collection member with the types it stores."""
        ordered = tuple(kinds.values())
        for index, child in enumerate(member.children):
            if child.type == ASTType.NAMED_ARGUMENT:
                self._visit_expecting(child, kinds.get(str(child.value)))
            else:
                self._visit_expecting(child, ordered[index] if index < len(ordered) else None)

    @staticmethod
    def _add_absent_fallback(member: ASTNode) -> None:
        """Write the fallback `None` of `map.get(key)`: the values are an Option, which says that nothing is there."""
        if len(member.children) != 1:
            return
        key = member.children[0]
        absent = ASTNode(ASTType.NONE_LITERAL, None, token=member.token)
        if key.type == ASTType.NAMED_ARGUMENT and key.value == "key":
            absent = ASTNode(ASTType.NAMED_ARGUMENT, "default", [absent], member.token)
        elif key.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
            return
        member.children.append(absent)

    def _map_contains_signature(self: Any, member: ASTNode, receiver_type: MapType) -> FunctionType:
        """Read what `map.contains` searches from its `by` argument: the literal 'key' (default) or 'value'.

        The mode picks the needle type and the runtime search, so it must be known at compile time.
        """
        named = ASTType.NAMED_ARGUMENT
        positional = [child for child in member.children if child.type != named]
        by = next((child.children[0] for child in member.children if child.type == named and child.value == "by"), None)
        if by is None and len(positional) > 1:
            by = positional[1]
        mode = "key" if by is None else by.value if by.type == ASTType.STRING_LITERAL else None
        if mode not in {"key", "value"}:
            self._raise_error("map.contains argument 'by' must be the literal 'key' or 'value'", by, code="E0344")
        member.metadata["map_contains_by"] = mode
        needle = receiver_type.key if mode == "key" else receiver_type.value
        if mode == "value":
            self._check_handle_comparison("in", needle, needle, member)
        names = (str(mode), "by") if by is not None else (str(mode),)
        return FunctionType("map.contains", (needle, STRING)[: len(names)], BOOL, parameter_names=names)
