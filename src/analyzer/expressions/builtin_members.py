"""Semantic analysis for the methods that the compiler provides on builtin types."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from src.analyzer.matrix.methods import MATRIX_LENGTH_HELP, matrix_methods
from src.analyzer.symbols import EnumSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    CHAR,
    FLOAT32,
    FLOAT64,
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
    TupleType,
    TypeParameterType,
    UnknownType,
    is_c_pointer,
)
from src.lexer.scanners import decode_string_value
from src.parser.schema import ASTNode, ASTType

MUTATING_METHODS = {"add", "append", "clear", "insert", "pop", "pop_first", "remove", "reverse", "set", "sort"}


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
    trim_start=({}, STRING),
    trim_end=({}, STRING),
    lower=({}, STRING),
    upper=({}, STRING),
    slice=({"start": INT64, "end": INT64}, STRING),
    split_once=({"separator": STRING}, OptionType(TupleType((STRING, STRING)))),
    lines=({}, CollectionType("list", STRING)),
    pad_start=({"width": INT64, "fill": CHAR}, STRING),
    pad_end=({"width": INT64, "fill": CHAR}, STRING),
    repeat=({"count": INT64}, STRING),
    find_last=({"text": STRING}, OptionType(INT64)),
    join=({"parts": CollectionType("list", STRING)}, STRING),
    len=({}, INT64),
)


_CHAR_METHODS = _methods(
    "char",
    is_letter=({}, BOOL),
    is_digit=({}, BOOL),
    is_space=({}, BOOL),
    lower=({}, STRING),
    upper=({}, STRING),
)
# `to_string()` without the digits is the one that every type has.
_FLOAT_METHODS = _methods("float", to_string=({"decimals": INT64}, STRING))
_PRIMITIVE_METHODS: dict[object, dict[str, FunctionType]] = {
    STRING: _STRING_METHODS,
    CHAR: _CHAR_METHODS,
    FLOAT32: _FLOAT_METHODS,
    FLOAT64: _FLOAT_METHODS,
}
# None of them changes anything or keeps an argument.
VALUE_METHODS = frozenset(name for methods in _PRIMITIVE_METHODS.values() for name in methods)
# The arguments that a call can leave out. A `slice` without an end takes the rest: a position past the end is the end.
_DEFAULTS: dict[str, dict[str, tuple[ASTType, object]]] = {
    "list.sort": {"descending": (ASTType.BOOLEAN_LITERAL, False)},
    "string.slice": {"end": (ASTType.INTEGER_LITERAL, 2**63 - 1)},
    "string.pad_start": {"fill": (ASTType.CHAR_LITERAL, " ")},
    "string.pad_end": {"fill": (ASTType.CHAR_LITERAL, " ")},
}


def has_builtin_methods(receiver: object) -> bool:
    """Report whether the compiler provides the methods of a type."""
    return (
        receiver in _PRIMITIVE_METHODS
        or isinstance(receiver, (ArrayType, CollectionType, MapType, MatrixType))
        or is_c_pointer(receiver)
    )


def builtin_methods(receiver: SemanticType) -> tuple[str, dict[str, FunctionType]] | None:
    """Return what to call a builtin receiver in errors and the signatures of its methods."""
    if receiver in _PRIMITIVE_METHODS:
        return str(receiver), _PRIMITIVE_METHODS[receiver]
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
            get=({"key": key, "fallback": value}, value),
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
            pop_first=({}, OptionType(element)),
            contains=({"value": element}, BOOL),
            search=({"value": element}, OptionType(INT64)),
            sort=({"descending": BOOL}, NONE),
            reverse=({}, NONE),
            clear=({}, NONE),
        )
    return None


def _sort_callback(call: ASTNode) -> ASTNode | None:
    """Return the argument `by` of a `sort`: the one with this name, or the first one when it has none."""
    for argument in call.children:
        if argument.type not in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} or argument.value == "by":
            return argument
    return None


def is_only_key(call: ASTNode) -> bool:
    """Report whether a call of `get` gives a key and no fallback."""
    if len(call.children) != 1 or call.children[0].type == ASTType.SPREAD_EXPRESSION:
        return False
    return call.children[0].type != ASTType.NAMED_ARGUMENT or call.children[0].value == "key"


def add_absent_fallback(call: ASTNode) -> None:
    """Write the fallback `None` of `get(key)` where the values are an Option, which says that nothing is there."""
    absent = ASTNode(ASTType.NONE_LITERAL, None, token=call.token)
    if call.children[0].type == ASTType.NAMED_ARGUMENT:
        absent = ASTNode(ASTType.NAMED_ARGUMENT, "fallback", [absent], call.token)
    call.children.append(absent)


def _become_char(literal: ASTNode) -> None:
    """Read `'.'` as `c'.'` where a method takes a `char`."""
    try:
        text = decode_string_value(str(literal.value))
    except ValueError:
        return
    if len(text) == 1:
        literal.type, literal.value = ASTType.CHAR_LITERAL, f"\\u{{{ord(text):x}}}"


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
            if member.type != ASTType.CALL_EXPRESSION:
                self._read_builtin_method(member, receiver_type)
            return self._raise_error(
                f"Unknown {owner} member '{member.value}'",
                member,
                code="E0362",
                help=MATRIX_LENGTH_HELP if owner == "matrix" and member.value == "len" else None,
            )
        if signature.name == "map.contains":
            signature = self._map_contains_signature(member, receiver_type)
        if signature.name in {"array.get", "list.get", "map.get"}:
            signature = self._get_signature(member, receiver_type, signature)
        if signature.name in {"pointer.read", "pointer.write", "pointer.offset"}:
            self._check_pointer_access(member, receiver_type)
        if isinstance(receiver_type, MatrixType):
            signature = self._matrix_signature(member, receiver_type, signature)
        ordered = (f"{signature.name} does not support element type", getattr(receiver_type, "element", None))
        by = _sort_callback(member) if signature.name == "list.sort" else None
        if by is not None:
            signature = self._sort_signature(by, receiver_type)
            ordered = ("list.sort cannot order by type", signature.parameters[0].returns)
        if signature.name in _DEFAULTS:
            signature = self._signature_with_defaults(member, signature)
        kinds = dict(zip(signature.parameter_names, signature.parameters, strict=True))
        self._visit_member_arguments(member, kinds, visited=by)
        if isinstance(receiver_type, MatrixType):
            self._check_matrix_arguments(node, member, receiver_type)
        if isinstance(receiver_type, (ArrayType, CollectionType)) and signature.name in {
            "array.contains",
            "list.contains",
        }:
            self._check_handle_comparison("in", receiver_type.element, receiver_type.element, member)
        if signature.name in {"list.sort", "list.search"}:
            if isinstance(ordered[1], TypeParameterType) and self._order_problem(ordered[1]) is not None:
                member.metadata["deferred_sorted_element"] = ordered
            else:
                self._check_sorted_element(*ordered, member)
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

    def _signature_with_defaults(self: Any, member: ASTNode, signature: FunctionType) -> FunctionType:
        """Give a call its own nodes for the arguments that it can leave out."""
        known = _DEFAULTS[signature.name]
        defaults = tuple(
            ASTNode(known[name][0], known[name][1], token=member.token) if name in known else None
            for name in signature.parameter_names
        )
        for default, kind in zip(defaults, signature.parameters, strict=True):
            if default is not None:
                self._visit_expecting(default, kind)
        return replace(signature, defaults=defaults)

    def _check_sorted_element(self: Any, problem: str, kind: SemanticType, node: ASTNode) -> None:
        self._require_order(kind, node, f"{problem} {kind}")

    def _sort_signature(self: Any, by: ASTNode, receiver_type: CollectionType) -> FunctionType:
        """Read the type that `sort` orders from its argument `by`, as `transform` reads that of its callback."""
        element = receiver_type.element
        self._visit_expecting(by, FunctionType("<lambda>", (element,), UnknownType()))
        callback = self._node_type(by.children[0] if by.type == ASTType.NAMED_ARGUMENT else by)
        self._require_known(callback)
        if not isinstance(callback, FunctionType) or len(callback.parameters) != 1:
            self._raise_error("list.sort expects a function with one parameter as 'by'", by, code="E0307")
        if callback.effects:
            self._raise_error("list.sort needs a 'by' without effects", by, code="E0375")
        self._require_known(callback.returns)
        expected = FunctionType(callback.name, (element,), callback.returns)
        return FunctionType("list.sort", (expected, BOOL), NONE, parameter_names=("by", "descending"))

    def _visit_member_arguments(
        self: Any, member: ASTNode, kinds: dict[str, SemanticType], visited: ASTNode | None = None
    ) -> None:
        """Visit the arguments of a collection member with the types it stores."""
        ordered = tuple(kinds.values())
        for index, child in enumerate(member.children):
            if child is visited:
                continue
            if child.type == ASTType.NAMED_ARGUMENT:
                kind, value = kinds.get(str(child.value)), child.children[0]
            else:
                kind, value = ordered[index] if index < len(ordered) else None, child
            if kind == CHAR and value.type == ASTType.STRING_LITERAL:
                _become_char(value)
            self._visit_expecting(child, kind)

    @staticmethod
    def _get_signature(member: ASTNode, receiver_type: Any, signature: FunctionType) -> FunctionType:
        """Choose between `get` with a fallback and without one."""
        if not isinstance(receiver_type, MapType):
            if len(member.children) < 2:
                return signature
            element = receiver_type.element
            return FunctionType(signature.name, (INT64, element), element, parameter_names=("index", "fallback"))
        if not is_only_key(member):
            return signature
        if isinstance(receiver_type.value, OptionType):
            add_absent_fallback(member)
            return signature
        found = OptionType(receiver_type.value)
        return FunctionType(signature.name, (receiver_type.key,), found, parameter_names=("key",))

    def _map_contains_signature(self: Any, member: ASTNode, receiver_type: MapType) -> FunctionType:
        """Read what `map.contains` searches from its `by` argument: `MapPart.Key` (default) or `MapPart.Value`.

        The part picks the needle type and the runtime search, so it must be known at compile time.
        """
        named = ASTType.NAMED_ARGUMENT
        positional = [child for child in member.children if child.type != named]
        by = next((child.children[0] for child in member.children if child.type == named and child.value == "by"), None)
        if by is None and len(positional) > 1:
            by = positional[1]
        mode = "key"
        if by is not None:
            part = self._core_symbol("MapPart")
            mode = self._written_variant(by, part)
            if mode is None:
                hidden = self.current_scope.lookup("MapPart") is not part
                self._raise_error(
                    "map.contains argument 'by' must be written as MapPart.Key or MapPart.Value",
                    by,
                    code="E0344",
                    help="This module has its own MapPart; give it another name" if hidden else None,
                )
        member.metadata["map_contains_by"] = mode
        needle = receiver_type.key if mode == "key" else receiver_type.value
        if mode == "value":
            self._check_handle_comparison("in", needle, needle, member)
        if by is None:
            return FunctionType("map.contains", (needle,), BOOL, parameter_names=(mode,))
        return FunctionType("map.contains", (needle, part.type), BOOL, parameter_names=(mode, "by"))

    def _written_variant(self: Any, node: ASTNode, enum: EnumSymbol) -> str | None:
        """The variant of the enum that the program writes here, in lower case."""
        if node.type == ASTType.RECORD_LITERAL:  # a visit has read it before
            name = str(node.value).rpartition(".")[2]
        elif node.type == ASTType.CLASS_MEMBER_ACCESS and len(node.children) == 1 and not node.children[0].children:
            name = str(node.children[0].value)
        else:
            return None
        written = str(node.value).partition(".")[0]
        return name.lower() if name in enum.variants and self.current_scope.lookup(written) is enum else None
