"""Iteration through the core protocols: `iter`, `reversed`, `for`, pipelines and spreads over an object, and `in`.

An operation on an object is a call that the program could write itself, so `for x in shelf` becomes
`for x in shelf.iter()`. Effects, purity, ownership and code generation then follow the call as any other.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.expressions.text import base_type
from src.analyzer.iterables import CONTAINER, NEEDLE, as_list, iterated_element
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ProtocolSymbol,
    VariableSymbol,
    module_codegen_prefix,
)
from src.analyzer.types import (
    BOOL,
    CALLABLE,
    INT64,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    EntryType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    ProtocolType,
    SemanticType,
    TupleType,
    TypeParameterType,
)
from src.parser.schema import ASTNode, ASTType

ITERATION_METHODS = frozenset({"iter", "reversed"})
_DECLARE = {
    "iter": "fn iter(self) -> Iterator[T]",
    "reversed": "fn reversed(self) -> Iterator[T]",
    "contains": "fn contains(self, value: T) -> bool",
}
_BOUNDS = {"iter": "Iterable", "reversed": "Reversible", "contains": "Container"}
# A program can have another function with this name.
_TO_LIST = FunctionSymbol("to_list", FunctionType("to_list", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True)


def _takes_only_self(signature: FunctionType) -> bool:
    return signature.parameter_names in {(), ("self",)}


class IterationAnalyzerMixin:
    def _object_method(self: Any, kind: SemanticType, name: str) -> tuple[bool, FunctionSymbol | None]:
        """Tell whether a value is an object, a protocol value or one of a type parameter, and find its method."""
        if isinstance(kind, TypeParameterType):
            bound = self._type_parameter_bound_type(kind.name)
            protocol = self._type_symbol(base_type(bound)) if bound is not None else None
            return True, protocol.methods.get(name) if isinstance(protocol, ProtocolSymbol) else None
        if not isinstance(base_type(kind), (ClassType, ProtocolType)):
            return False, None
        symbol = self._type_symbol(base_type(kind))
        if isinstance(symbol, ProtocolSymbol):
            return True, symbol.methods.get(name)
        return True, self._find_method(symbol, name) if isinstance(symbol, ClassSymbol) else None

    def _require_object_method(
        self: Any, kind: SemanticType, name: str, node: ASTNode, message: str, code: str
    ) -> FunctionSymbol | None:
        """Return the method that an operation on an object calls, or None when the value is not an object."""
        if isinstance(kind, MatrixType):
            advice = "Use `to_flat_list()` for its elements, or `to_rows()` for its rows"
            self._raise_error(message, node, TypeMismatchError, code=code, help=advice)
        is_object, method = self._object_method(kind, name)
        if not is_object:
            return None
        signature = method.type if method is not None and not method.is_static else None
        if isinstance(signature, FunctionType) and (
            signature.returns == BOOL and len([own for own in signature.parameter_names if own != "self"]) == 1
            if name == "contains"
            else isinstance(signature.returns, IteratorType) and _takes_only_self(signature)
        ):
            return method
        if method is not None:
            note = f"'{kind}.{name}' does not have the signature that the built-in operation calls"
            advice = f"Declare it as `{_DECLARE[name]}`, or give the method another name"
        elif isinstance(kind, TypeParameterType):
            named = self._names_core_protocol(_BOUNDS[name])
            note = None
            advice = f"Give '{kind}' a bound such as [{kind}: {_BOUNDS[name]}[int32]]" if named else ""
        else:
            note, advice = None, f"Declare `{_DECLARE[name]}` in '{self._type_symbol(base_type(kind)).name}'"
        return self._raise_error(message, node, TypeMismatchError, code=code, note=note, help=advice or None)

    def _iterated(self: Any, source: ASTNode, message: str, code: str = "E0307") -> ASTNode:
        """Return `source.iter()` for a visited object, and any other source as it is."""
        if self._require_object_method(self._node_type(source), "iter", source, message, code) is None:
            return source
        call = ASTNode(type=ASTType.CALL_EXPRESSION, value="iter", token=source.token)
        return self._visit_method_of_call(call, source, "iter", visited=True)

    def _loop_entries(self: Any, source: ASTNode, names: int) -> tuple[ASTNode, bool]:
        """Return what a `for` over a visited value reads, and whether it gives entries that the names take apart.

        A map of a class, whose `iter` gives entries, is read as a map: a key, or a key and its value. A MultiMap gives
        each value of a key as an entry, so its class declares `iter_keys` for a loop with one name.
        """
        if names == 1 and self._has_repeated_keys(self._node_type(source)):
            call = ASTNode(type=ASTType.CALL_EXPRESSION, value="iter_keys", token=source.token)
            outside, self._writing_derived = self._writing_derived, True  # Only the compiler calls it.
            try:
                return self._visit_method_of_call(call, source, "iter_keys", visited=True), False
            finally:
                self._writing_derived = outside
        found = self._iterated(source, "Value is not iterable", "E0300")
        kind = self._node_type(found)
        return found, found is not source and isinstance(kind, IteratorType) and isinstance(kind.element, EntryType)

    def _has_repeated_keys(self: Any, kind: SemanticType) -> bool:
        symbol = self._type_symbol(base_type(kind)) if isinstance(base_type(kind), ClassType) else None
        if not isinstance(symbol, ClassSymbol):
            return False
        owner = symbol.owner(self._method_owner(symbol, "iter_keys") or "")
        return owner is not None and owner.unique_name.startswith(module_codegen_prefix("std.data.collections"))

    def _iterate_source(self: Any, node: ASTNode, source: ASTNode) -> ASTNode:
        """Give a stage of a pipeline the iterator of an object that is its source."""
        iterated = self._iterated(source, f"{node.value} expects an iterable source")
        if iterated is not source:
            node.children = [iterated, *node.children[1:]]
        return iterated

    def _visit_reversed_call(self: Any, node: ASTNode) -> ASTNode:
        """Analyze `reversed(value)` as `value.reversed()`."""
        if len(node.children) != 1 or node.children[0].type == ASTType.NAMED_ARGUMENT:
            self._raise_error("reversed expects exactly one value", node, code="E0306")
        if node.children[0].type == ASTType.SPREAD_EXPRESSION:
            self._raise_error("reversed cannot spread its argument", node, code="E0381")
        source = self._safe_visit(node.children[0])
        kind = self._node_type(source)
        self._require_known(kind)
        message = f"reversed does not support {kind}"
        method = self._require_object_method(kind, "reversed", node, message, "E0307")
        if method is None and iterated_element(kind, "reversed") is None:
            self._raise_error(
                message,
                node,
                TypeMismatchError,
                code="E0307",
                help="Use a list, an array, a tuple[T, ...], a string, or a range",
            )
        return self._visit_method_of_call(node, source, "reversed", visited=True)

    def _spread_source(self: Any, child: ASTNode, source: ASTNode) -> SemanticType:
        """Return the list that `...source` in a list stands for, or the type of a source that has none.

        The iterator of an object can fail, so the spread is `...try to_list(source)`, which gives the error to the
        caller of the function. The other built-in types give all their elements at once.
        """
        kind = self._node_type(source)
        element = iterated_element(kind)
        if (
            isinstance(kind, MapType)
            or element is None
            and not (isinstance(kind, MatrixType) or self._object_method(kind, "iter")[0])
        ):
            return kind
        if element is not None and not isinstance(kind, IteratorType):
            listed = isinstance(kind, CollectionType) and kind.name.startswith("list[")
            return kind if listed else CollectionType("list", element)
        source = self._iterated(source, "List spread requires a list or an iterable source", "E0300")
        self._require_pipeline_result(child, "A spread of an iterator requires")
        call = ASTNode(type=ASTType.CALL_EXPRESSION, value="to_list", children=[source], token=source.token)
        call.metadata = {"resolved_symbol": _TO_LIST, "is_builtin_call": True}
        attempt = ASTNode(type=ASTType.TRY_EXPRESSION, children=[call], token=source.token)
        child.children[0] = attempt
        return self._node_type(self._visit_expecting(attempt, None))

    def _visit_container_test(self: Any, node: ASTNode, needle: SemanticType, container: SemanticType) -> bool:
        """Analyze `needle in container` for an object, which calls its `contains`."""
        message = f"Cannot check membership of {needle} in {container}"
        method = self._require_object_method(container, "contains", node, message, "E0300")
        if method is None:
            return False
        if method.type.effects:
            note = f"'{container}.contains' performs {', '.join(sorted(method.type.effects))}, and `in` cannot"
            advice = "Call the method: `values.contains(x)`"
            self._raise_error(message, node, TypeMismatchError, code="E0300", note=note, help=advice)
        item, others = node.children
        if not isinstance(self._node_type(item), JunctionType):
            expected = self._searched_type(container, method.type)
            needle = self._placed_type(item, expected)
            # The objects of a junction all read one value.
            alone = not isinstance(self._node_type(others), JunctionType)
            if alone and needle != expected and self._is_assignable(expected, needle, item):
                self._convert_storage(item, expected)
                needle = self._value_type(item)
        previous = self.current_scope
        self._enter_scope()
        try:
            for name, kind in ((CONTAINER, container), (NEEDLE, needle)):
                self.current_scope.define(name, VariableSymbol(name, kind, is_mutable=True, is_initialized=True))
            argument = ASTNode(type=ASTType.IDENTIFIER, value=NEEDLE, token=node.children[0].token)
            call = ASTNode(type=ASTType.CALL_EXPRESSION, value="contains", children=[argument], token=node.token)
            access = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=CONTAINER, children=[call], token=node.token)
            self.visit(access)
        finally:
            self._leave_scope(previous)
        node.metadata["container_call"] = access
        return True

    def _searched_type(self: Any, container: SemanticType, method: FunctionType) -> SemanticType:
        """Return the type that `contains` of an object takes, with the type arguments of the object."""
        if isinstance(container, TypeParameterType):
            container = self._type_parameter_bound_type(container.name)
        symbol = self._type_symbol(base_type(container))
        if isinstance(symbol, ClassSymbol):
            bindings = self._class_type_bindings(container, symbol)
            method = self._method_signature(symbol, container, "contains", method, bindings)
        elif isinstance(container, GenericType):
            names = getattr(container.base, "type_parameters", ())
            method = self._substitute_type(method, dict(zip(names, container.arguments, strict=True)))
        return method.parameters[-1]

    # The methods that a type has from the compiler.

    def _visit_iteration_method(self: Any, node: ASTNode, member: ASTNode, kind: SemanticType) -> ASTNode | None:
        """Analyze `x.iter()` and `x.reversed()` on a built-in type."""
        element = iterated_element(kind, member.value)
        if element is None:
            return None
        if member.children:
            self._raise_error(f"{member.value} expects no arguments", member, code="E0306")
        self._reject_complex_iteration(member, kind)
        member.metadata["provided_method"] = kind
        self._record_type(member, IteratorType(element))
        self._record_type(node, IteratorType(element))
        return node

    def _iteration_signature(self: Any, kind: SemanticType, name: str) -> FunctionType | None:
        """Return the signature that a method of `Iterable`, `Reversible`, `Container` or `Indexable` has in a type."""
        if isinstance(kind, TupleType) and any(map(self._contains_complex_value, kind.elements)):
            return None  # Nothing reads the complex values of a tuple one by one.
        listed: Any = as_list(kind)
        indexed = isinstance(listed, (ArrayType, CollectionType)) and iterated_element(listed, "reversed") is not None
        if name in ITERATION_METHODS:
            element = iterated_element(kind, name)
            return self._requirement(name, (), IteratorType(element)) if element is not None else None
        if name == "get":
            return self._requirement(name, (INT64,), listed.element) if indexed else None
        if name != "contains":
            return None
        if isinstance(listed, MapType) or listed == STRING:
            return self._requirement(name, (getattr(listed, "key", STRING),), BOOL)
        if not isinstance(listed, (ArrayType, CollectionType)) or not self._has_equality(listed.element, hashed=False):
            return None
        return self._requirement(name, (listed.element,), BOOL)

    @staticmethod
    def _requirement(name: str, parameters: tuple[SemanticType, ...], returns: SemanticType) -> FunctionType:
        return FunctionType(name, (TypeParameterType("Self"), *parameters), returns)

    def _provides_iteration(self: Any, kind: SemanticType, name: str, signature: FunctionType) -> bool:
        """Report whether a built-in type has a method of these protocols as a protocol requires it."""
        given = self._iteration_signature(kind, name)
        return (
            given is not None
            and signature.parameters[1:] == given.parameters[1:]
            and signature.returns == given.returns
        )
