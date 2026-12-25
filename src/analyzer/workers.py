"""Semantic rules of std.concurrent.worker: what can cross between workers, and what can start one."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from src.analyzer.core_protocols import ERROR
from src.analyzer.schema import TypeMismatchError
from src.analyzer.standard import WORKER_ERROR
from src.analyzer.symbols import FunctionSymbol, ModuleSymbol, Symbol
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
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
    EnumType,
    FunctionType,
    GenericType,
    HandleType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    ReceiverType,
    RecordType,
    ResultType,
    SemanticType,
    SenderType,
    SharedBufferType,
    TaskType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
    WorkerType,
)
from src.parser.schema import ASTNode, ASTType

SPAWN = "sigil_worker_spawn"
SEND = "sigil_worker_send"
# The natives that hand a value of their type arguments to another worker, or take one.
CROSSINGS = frozenset({SPAWN, "sigil_worker_channel"})
# The effects that the compiler adds by itself. A worker may block: only its own thread stops.
_BUILTIN_EFFECTS = frozenset({"Blocking"})
_SCALARS = frozenset({NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX, STRING})
_CONTAINERS = (ArrayType, CollectionType, MapType, OptionType, ResultType, TupleType, UnionType)
DEFERRED_SENDABLE = "deferred_sendable"
_ENTRY_HELP = "Declare a function at the top level of a module and pass its name"


class WorkerAnalyzerMixin:
    def _visit_CallExpression(self: Any, node: ASTNode) -> ASTNode:
        if "std.concurrent.worker" not in self.modules:
            return super()._visit_CallExpression(node)  # type: ignore[misc]
        symbol = node.metadata.get("resolved_symbol") or self.current_scope.lookup(str(node.value))
        native = symbol.native_intrinsic if isinstance(symbol, FunctionSymbol) else None
        if native == SPAWN:
            return self._visit_worker_spawn(node, symbol)
        super()._visit_CallExpression(node)  # type: ignore[misc]
        if native in CROSSINGS:
            self._check_sendable(node.metadata.get("resolved_type_arguments", ()), node)
        return node

    def _visit_worker_spawn(self: Any, node: ASTNode, spawn: FunctionSymbol) -> ASTNode:
        """Check `spawn(entry, ...)` as a call that takes the parameters of the entry after the entry."""
        if "type_arguments" in node.metadata:
            help_text = "Write the type arguments after the name of the function: `worker.spawn(work[int32], 1)`"
            self._raise_error("'worker.spawn' is not generic", node, TypeMismatchError, code="E0372", help=help_text)
        if not node.children:
            self._raise_entry_error("A worker starts with the name of a top-level function", node)
        entry, written = self._check_worker_entry(node.children[0])
        node.metadata["resolved_symbol"] = _spawn_for(spawn, entry)
        if written:
            node.metadata["type_arguments"] = written
        try:
            super()._visit_CallExpression(node)  # type: ignore[misc]
        finally:
            node.metadata.pop("type_arguments", None)
        signature = node.metadata.get("specialized_signature")
        if signature is None:
            return node  # The type of an argument is unknown, which its own error reports.
        parameters, returned = signature.parameters[1:], signature.parameters[0].returns
        given = signature.returns.success.element
        node.metadata["resolved_type_arguments"] = (*parameters, returned, given)
        self._check_sendable((*parameters, given), node)
        return node

    def _check_worker_entry(self: Any, entry: ASTNode) -> tuple[FunctionSymbol, tuple[ASTNode, ...]]:
        """Require the name of a top-level function without an effect of the program.

        Return the function, and the type arguments written after its name.
        """
        if entry.type == ASTType.NAMED_ARGUMENT:
            self._raise_error(
                "The function of a worker is the first argument, without a name",
                entry,
                TypeMismatchError,
                code="E0330",
                help="Write `worker.spawn(work, ...)`: a name belongs to a parameter of the function",
            )
        symbol = self._named_function(entry)
        if symbol is None:
            self._raise_entry_error("A worker starts with the name of a top-level function", entry)
        signature = symbol.type
        effects = sorted(signature.effects - _BUILTIN_EFFECTS)
        if effects:
            self._raise_error(
                f"Worker entry '{symbol.name}' has the effect {', '.join(effects)}",
                entry,
                TypeMismatchError,
                code="E0331",
                note="The handlers of the code that starts a worker do not exist in the worker",
                help="Handle the effect inside the function",
            )
        # A junction does not fit the type parameters of `spawn`, so the call would report the function instead.
        parts = [*signature.parameters, _awaited(signature.returns)]
        self._reject_junctions(parts, entry)
        written = self._written_entry_arguments(entry)
        if None in written or len(written) != len(symbol.type_parameters):
            self.visit(entry)
            self._raise_entry_error(f"The type arguments of '{symbol.name}' are not clear", entry)
        if written:
            bindings = dict(zip(symbol.type_parameters, map(self._type_from_ast, written), strict=True))
            self._reject_junctions([self._substitute_type(part, bindings) for part in parts], entry)
        return symbol, written

    def _written_entry_arguments(self: Any, entry: ASTNode) -> tuple[ASTNode | None, ...]:
        if entry.type == ASTType.INDEX_EXPRESSION:
            return (self._ambiguous_type_argument(entry.children[1]),)
        while entry.children:
            entry = entry.children[0]
        return tuple(entry.metadata.get("type_arguments", ()))

    def _reject_junctions(self: Any, types: list[SemanticType], node: ASTNode) -> None:
        for semantic_type in types:
            if any(isinstance(part, JunctionType) for part in component_types(semantic_type)):
                self._reject_unsendable(semantic_type, node)

    def _sent_parameters(
        self: Any, parameters: tuple[SemanticType, ...], arguments: list[SemanticType | None]
    ) -> tuple[SemanticType, ...]:
        """After a Sender, its channel decides the type of the messages, so a literal adapts to it."""
        if not parameters or not isinstance(parameters[0], SenderType) or not isinstance(arguments[0], SenderType):
            return parameters
        bindings: dict[str, SemanticType] = {}
        if isinstance(parameters[0].element, TypeParameterType):
            bindings[parameters[0].element.name] = arguments[0].element
        return parameters[0], *(self._substitute_type(part, bindings) for part in parameters[1:])

    def _reject_call_only_value(self: Any, symbol: object, node: ASTNode) -> None:
        super()._reject_call_only_value(symbol, node)  # type: ignore[misc]
        if getattr(symbol, "native_intrinsic", None) in CROSSINGS:
            name = "spawn" if symbol.native_intrinsic == SPAWN else "channel"  # type: ignore[attr-defined]
            self._raise_error(f"'worker.{name}' can only be called: it is not a value", node, code="E0371")

    def _raise_entry_error(self: Any, message: str, node: ASTNode) -> None:
        self._raise_error(message, node, TypeMismatchError, code="E0330", help=_ENTRY_HELP)

    def _named_function(self: Any, node: ASTNode) -> FunctionSymbol | None:
        """The top-level function that an expression names, or None for any other value."""
        symbol: Symbol | None = None
        if node.type == ASTType.INDEX_EXPRESSION:
            # `identity[Point]` reads as an index until its name is known to be generic.
            function = self._named_function(node.children[0])
            return function if function is not None and function.type_parameters else None
        if node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            symbol = self.current_scope.lookup(str(node.value))
        while node.type == ASTType.CLASS_MEMBER_ACCESS and node.children:
            node = node.children[0]
            if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                return None
            symbol = symbol.members.get(str(node.value)) if isinstance(symbol, ModuleSymbol) else None
        if not isinstance(symbol, FunctionSymbol) or symbol.is_builtin or not isinstance(symbol.type, FunctionType):
            return None
        metadata = symbol.declaration.metadata if isinstance(symbol.declaration, ASTNode) else {}
        if metadata.get("local_function"):
            return None
        if "predecorated_signature" in metadata:
            self._raise_entry_error(
                f"A worker cannot start with '{symbol.name}': its decorator can return a closure", node
            )
        return symbol

    def _check_sendable(self: Any, types: tuple[SemanticType, ...], node: ASTNode) -> None:
        for semantic_type in types:
            if any(isinstance(part, TypeParameterType) for part in component_types(semantic_type)):
                node.metadata.setdefault(DEFERRED_SENDABLE, []).append(semantic_type)
            else:
                self._reject_unsendable(semantic_type, node)

    def _reject_unsendable(self: Any, semantic_type: SemanticType, node: ASTNode) -> None:
        problem = self._unsendable_part(semantic_type)
        if problem is None:
            return
        part, note, help_text = problem
        inside = "" if part == semantic_type else f": it holds '{part}'"
        self._raise_error(
            f"Type '{semantic_type}' is not sendable between workers{inside}",
            node,
            TypeMismatchError,
            code="E0329",
            note=note,
            help=help_text,
        )

    def _check_specialized_handle_rules(
        self: Any, body_node: ASTNode, body_type: SemanticType | None, bindings: dict[str, SemanticType], call: ASTNode
    ) -> None:
        super()._check_specialized_handle_rules(body_node, body_type, bindings, call)  # type: ignore[misc]
        deferred = body_node.metadata.get(DEFERRED_SENDABLE)
        if deferred is not None:
            self._check_sendable(tuple(self._substitute_type(part, bindings) for part in deferred), call)

    def _unsendable_part(
        self: Any, semantic_type: SemanticType, seen: frozenset[str] = frozenset()
    ) -> tuple[SemanticType, str, str] | None:
        """The first type inside a type whose values cannot cross, with the reason and what to do."""
        semantic_type = semantic_type.wide or semantic_type  # A refinement crosses as its base type.
        if semantic_type in _SCALARS or isinstance(
            semantic_type, (MatrixType, SharedBufferType, SenderType, ReceiverType, UnknownType, TypeParameterType)
        ):
            return None
        if semantic_type.name in seen:
            return None
        seen = seen | {semantic_type.name}
        record = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        parts: list[Any] = []
        if isinstance(record, RecordType):
            parts = self._record_field_types(semantic_type)
        elif isinstance(semantic_type, EnumType):
            parts = [part for name in semantic_type.variants() for part in semantic_type.fields(name).values()]
        elif isinstance(semantic_type, _CONTAINERS):
            parts = [
                part
                for name in ("element", "elements", "key", "value", "inner", "success", "error", "members")
                for value in (getattr(semantic_type, name, None),)
                for part in (value if isinstance(value, tuple) else (value,))
                if isinstance(part, SemanticType)
            ]
        else:
            return (semantic_type, *_reason(record))
        problems = (self._unsendable_part(part, seen) for part in parts)
        return next((problem for problem in problems if problem is not None), None)


def _spawn_for(spawn: FunctionSymbol, entry: FunctionSymbol) -> FunctionSymbol:
    """The native for one entry: it takes the entry, and then what the entry takes, with its names and defaults."""
    kind = entry.type
    assert isinstance(spawn.type, FunctionType) and isinstance(kind, FunctionType)
    count = len(kind.parameters)
    signature = replace(
        spawn.type,
        parameters=(kind, *kind.parameters),
        # No argument can have the first name, because the entry has a place and no name.
        parameter_names=("the function", *kind.parameter_names),
        defaults=(None, *(kind.defaults or (None,) * count)),
        default_effects=(frozenset(), *(kind.default_effects or (frozenset(),) * count)),
        returns=ResultType(WorkerType(_given(_awaited(kind.returns))), WORKER_ERROR),
    )
    return replace(
        spawn,
        type=signature,
        signature=signature,
        type_parameters=entry.type_parameters,
        type_parameter_bounds=entry.type_parameter_bounds,
    )


def _awaited(returned: SemanticType) -> SemanticType:
    """An async entry returns a Task, and the worker gives the result of that Task."""
    return returned.result if isinstance(returned, TaskType) else returned


def _given(result: SemanticType) -> SemanticType:
    """What `join` gives when all goes well. An Error or a WorkerError of the entry is an error of the join."""
    if isinstance(result, ResultType) and result.error in (ERROR, WORKER_ERROR):
        return result.success
    return result


def _reason(semantic_type: SemanticType) -> tuple[str, str]:
    if isinstance(semantic_type, ClassType):
        return (
            "Values cross between workers by copy, and an object has an identity and fields that change",
            "Send a record with the fields that the worker needs",
        )
    if isinstance(semantic_type, ProtocolType):
        return "A protocol value can hold an object", "Send the record or the basic value itself"
    if isinstance(semantic_type, FunctionType):
        return "A function value can hold objects of its worker", "Send the values, and name the function in the worker"
    if isinstance(semantic_type, IteratorType):
        return "An iterator reads values of its worker", "Collect the values into a list, and send the list"
    if isinstance(semantic_type, JunctionType):
        return "A junction can hold an object", "Send a list, and build the junction in the worker"
    if isinstance(semantic_type, HandleType):
        return (
            f"A {semantic_type.kind} belongs to the event loop of the worker that made it",
            "Send the values that it gives, or a Sender for them",
        )
    return "Only plain values cross between workers", "Send the values that it is made from"


__all__ = ["CROSSINGS", "SEND", "SPAWN", "WorkerAnalyzerMixin"]
