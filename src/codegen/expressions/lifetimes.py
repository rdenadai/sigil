"""Keep each value that an expression reads from a variable until a later part of the expression ends.

An operand that names a variable or a field borrows its value. A later operand can replace that variable,
which releases the value. `mark_replaced_reads` finds these reads before code generation, and `keep_value`
takes a reference to each one, which the expression that uses it releases when it ends.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import PrimitiveType
from src.lexer.token import TokenOperator
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType

# Metadata of a read whose value, and of an access or a call whose receiver or callee, a later part can replace.
REPLACED_READ = "replaced_read"
REPLACED_RECEIVER = "replaced_receiver"
REPLACED_CALLEE = "replaced_callee"
# Metadata of the expression that contains one of them. It releases the values when it ends.
KEEPS_VALUES = "keeps_values"
# Metadata of a pipe: the names that it assigns. The call that replaces a pipe is visited again.
_PIPE_ASSIGNS = "pipe_assigns"

# In a summary of the names that an expression assigns, an entry for each variable that a function assigns.
_CALLS = "()"
_ANY_CALL = frozenset({_CALLS})

_LEAVES = {
    ASTType.IDENTIFIER,
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.COMPLEX_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.NONE_LITERAL,
}
# A tuple or a record takes its own references while its other parts run, and a match takes one to its subject.
_OPERANDS_BORROW = {
    ASTType.ARRAY_LITERAL,
    ASTType.BINARY_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.CHAINED_COMPARISON_EXPRESSION,
    ASTType.INDEX_EXPRESSION,
    ASTType.JUNCTION_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.LOGICAL_EXPRESSION,
    ASTType.MAP_LITERAL,
    ASTType.PERFORM_EXPRESSION,
    ASTType.RANGE_EXPRESSION,
    ASTType.SET_LITERAL,
    ASTType.STRING_TEMPLATE,
}
_RUN_FUNCTIONS = {
    ASTType.AWAIT_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.CUSTOM_NUMERIC_LITERAL,
    ASTType.HANDLE_EXPRESSION,
    ASTType.PERFORM_EXPRESSION,
    ASTType.PIPE_EXPRESSION,
    ASTType.RESUME_EXPRESSION,
    ASTType.YIELD_FROM_STATEMENT,
    ASTType.YIELD_STATEMENT,
}
# These run a method of a class only for an operand that is not a number, a string or another primitive value.
_RUN_METHODS = {
    ASTType.BINARY_EXPRESSION,
    ASTType.CAST_EXPRESSION,
    ASTType.CHAINED_COMPARISON_EXPRESSION,
    ASTType.LOGICAL_EXPRESSION,
    ASTType.MAP_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.STRING_TEMPLATE,
}
# The body of a declaration or a lambda runs later, not in the expression that contains it.
_RUN_LATER = {
    ASTType.CLASS_DECLARATION,
    ASTType.CLASS_METHOD,
    ASTType.FUNCTION_DECLARATION,
    ASTType.LAMBDA_EXPRESSION,
    ASTType.MAIN_DECLARATION,
}
_RECEIVER_EXPRESSIONS = ("junction_receiver_expression", "junction_callable_receiver_expression")


class KeptValue:
    """The type of an entry of the expression temporaries whose value is in a slot, zero while nothing is kept."""

    def __init__(self, semantic_type: object) -> None:
        self.semantic_type = semantic_type


def mark_replaced_reads(body: Iterable[ASTNode], analysis: Any) -> None:
    """Mark each read whose value a later part of its expression can release.

    The analysis names each field that the program assigns, and each module variable that a function assigns.
    """
    releases_run_code = analysis.get("releases_run_code", analysis.get("uses_generators", False))
    marker = _Marker(frozenset(analysis.get("replaced_names", ())), analysis["node_types"], releases_run_code)
    for node in body:
        marker.visit(node)


class _Marker:
    def __init__(self, replaced: frozenset[str], types: dict[int, Any], releases_run_code: bool) -> None:
        self.replaced = replaced
        self.types = types
        self.releases_run_code = releases_run_code

    def visit(self, node: ASTNode) -> frozenset[str] | None:
        """Mark the reads in a tree. Return the names that it assigns when it runs."""
        kind = node.type
        if kind in _LEAVES:
            return None
        if kind == ASTType.CLASS_MEMBER_ACCESS:
            return self._member_access(node)
        operands = node.children
        metadata = node.metadata
        if kind == ASTType.CALL_EXPRESSION:
            operands = self._with_defaults(node)
            if (receiver := metadata.get("junction_callable_receiver_expression")) is not None:
                operands = [receiver, *operands]
        elif kind == ASTType.MAP_LITERAL:
            operands = [part for entry in operands for part in entry.children or (entry,)]
        elif kind == ASTType.PIPE_EXPRESSION:
            if _PIPE_ASSIGNS in metadata:
                return metadata[_PIPE_ASSIGNS]
            if (member_call := metadata.get("pipe_member_call")) is not None:
                operands = [member_call]
        elif kind == ASTType.COALESCE_EXPRESSION:
            operands = _coalesce_parts(node)
        elif isinstance(node.value, (ASTNode, list, ASTFunctionDeclaration, ASTDeclaration)):
            operands = [*_nested(node.value), *operands]
        if kind == ASTType.CUSTOM_NUMERIC_LITERAL and "expanded_expression" in metadata:
            operands = [metadata["expanded_expression"]]
        assigned = self._operands(operands, node if kind in _OPERANDS_BORROW else None)
        if kind == ASTType.CALL_EXPRESSION:
            self._mark_callee(node, assigned)
        if kind in _RUN_LATER:
            return None
        if kind in _RUN_FUNCTIONS or (kind in _RUN_METHODS and not all(map(self._is_primitive, operands))):
            assigned = _ANY_CALL if assigned is None else assigned | _ANY_CALL
            if kind == ASTType.PIPE_EXPRESSION:
                metadata[_PIPE_ASSIGNS] = assigned
            return assigned
        if kind == ASTType.ASSIGNMENT_EXPRESSION:
            # The object whose field holds the result can lose its last other reference while the value runs.
            holder = operands[0].metadata.get("junction_receiver_expression")
            if holder is not None and (
                holder.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                or assigned is not None
                and self._replaces(assigned, holder)
            ):
                metadata[REPLACED_READ] = True
            if self.releases_run_code and not self._is_primitive(node):
                assigned = _ANY_CALL.union(assigned or ())
            return frozenset({_target_name(operands[0])}).union(assigned or ())
        if kind == ASTType.UNARY_EXPRESSION and node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            return frozenset({_target_name(operands[0])}).union(assigned or ())
        if kind == ASTType.DESTRUCTURING_ASSIGNMENT:
            return frozenset(_pattern_names(operands[1])).union(assigned or ())
        return assigned

    def _operands(self, operands: list[ASTNode], borrower: ASTNode | None) -> frozenset[str] | None:
        """Visit operands, which run from left to right. Mark each one that a later one replaces in its borrower."""
        later: frozenset[str] | None = None
        by_part = borrower is not None and borrower.type == ASTType.STRING_TEMPLATE
        for operand in reversed(operands):
            # A template writes each part before it reads the next one, and an object can have its own `to_string`.
            writes = by_part and operand.type != ASTType.STRING_LITERAL and not self._is_primitive(operand)
            if operand.type in _LEAVES and not writes and (later is None or operand.type != ASTType.IDENTIFIER):
                continue
            if borrower is not None and later is not None:
                read = operand
                if read.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} and read.children:
                    read = read.children[0]
                if self._replaces(later, read):
                    read.metadata[REPLACED_READ] = True
                    borrower.metadata[KEEPS_VALUES] = True
            assigned = self.visit(operand)
            if (
                borrower is not None
                and operand.type == ASTType.ASSIGNMENT_EXPRESSION
                and REPLACED_READ in operand.metadata
            ):
                borrower.metadata[KEEPS_VALUES] = True
            if writes:
                assigned = _ANY_CALL if assigned is None else assigned | _ANY_CALL
            if later is None:
                later = assigned
            elif assigned is not None:
                later |= assigned
        return later

    def _is_primitive(self, node: ASTNode) -> bool:
        return isinstance(self.types.get(id(node)), PrimitiveType)

    def _with_defaults(self, call: ASTNode) -> list[ASTNode]:
        """Return the arguments in the order in which a call evaluates them: the omitted ones run last."""
        omitted = call.metadata.get("bound_argument_defaults")
        if not omitted or True not in omitted:
            return call.children
        bound = call.metadata["bound_arguments"]
        return [*call.children, *(node for node, default in zip(bound, omitted, strict=True) if default)]

    def _member_access(self, node: ASTNode) -> frozenset[str] | None:
        assigned = receiver = None
        for key in _RECEIVER_EXPRESSIONS:
            if (part := node.metadata.get(key)) is not None:
                receiver = part
                assigned = self.visit(part)
        access = node
        fields = []
        while access.children and access.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
            access = access.children[0]
            fields.append(str(access.value))
        if not access.children:
            return assigned
        call = access.children[0]
        arguments = self.visit(call)
        if KEEPS_VALUES in call.metadata:
            node.metadata[KEEPS_VALUES] = True
        if arguments is None:
            return assigned
        if receiver is not None and self._replaces(arguments, receiver):
            receiver.metadata[REPLACED_READ] = node.metadata[KEEPS_VALUES] = True
        if self._root_replaced(arguments, node) or self._fields_replaced(arguments, fields):
            access.metadata[REPLACED_RECEIVER] = True
            node.metadata[KEEPS_VALUES] = True
        return arguments if assigned is None else assigned | arguments

    def _mark_callee(self, call: ASTNode, arguments: frozenset[str] | None) -> None:
        """Mark a call of a closure that its arguments, or its own body, can replace in its variable."""
        if arguments is not None and str(call.value) in arguments or _global_name(call) in self.replaced:
            call.metadata[REPLACED_CALLEE] = call.metadata[KEEPS_VALUES] = True

    def _replaces(self, later: frozenset[str], read: ASTNode) -> bool:
        if read.type == ASTType.ASSIGNMENT_EXPRESSION:
            read = read.children[0]
        if read.type == ASTType.IDENTIFIER:
            return self._root_replaced(later, read)
        if read.type != ASTType.CLASS_MEMBER_ACCESS:
            return False
        fields = []
        access = read
        while access.children:
            access = access.children[0]
            if access.type == ASTType.CALL_EXPRESSION:
                return False  # The result of a method is a value of its own.
            fields.append(str(access.value))
        return self._root_replaced(later, read) or self._fields_replaced(later, fields)

    def _root_replaced(self, later: frozenset[str], read: ASTNode) -> bool:
        return str(read.value) in later or _CALLS in later and _global_name(read) in self.replaced

    def _fields_replaced(self, later: frozenset[str], fields: list[str]) -> bool:
        return any(field in later or _CALLS in later and field in self.replaced for field in fields)


def _coalesce_parts(node: ASTNode) -> list[ASTNode]:
    """Return the parts of `a ?? b ?? c`, which nests to the right in a long chain."""
    parts = []
    while node.type == ASTType.COALESCE_EXPRESSION:
        parts.append(node.children[0])
        node = node.children[1]
    return [*parts, node]


def _nested(value: Any) -> Iterable[ASTNode]:
    """Return the nodes in the value of a node."""
    if isinstance(value, ASTNode):
        return (value,)
    if isinstance(value, list):
        return [item for item in value if isinstance(item, ASTNode)]
    if isinstance(value, ASTFunctionDeclaration):
        return [parameter.default for parameter in value.params if isinstance(parameter.default, ASTNode)]
    return ()


def _global_name(node: ASTNode) -> str | None:
    """Return the name that the program gives to the module variable of a read."""
    metadata = node.metadata
    for key in ("resolved_receiver_symbol", "module_value_symbol", "resolved_symbol"):
        if (name := getattr(metadata.get(key), "codegen_name", None)) is not None:
            return name
    return metadata.get("codegen_name")


def _target_name(target: ASTNode) -> str:
    while target.children:
        target = target.children[0]
    return str(target.value)


def _pattern_names(pattern: ASTNode) -> list[str]:
    names = []
    pending = [pattern]
    while pending:
        current = pending.pop()
        if current.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
            names.append(str(current.value))
        elif current.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            names.append(_target_name(current))
            continue
        pending.extend(current.children)
    return names


def keep_value(codegen: Any, value: ir.Value, semantic_type: Any) -> ir.Value:
    """Take a reference to a borrowed value until the expression that uses it ends."""
    semantic_type = codegen._substitute_type(semantic_type, codegen._type_substitutions)
    if not (
        codegen._type_ops_contains_complex(semantic_type)
        or codegen._managed_runtime(semantic_type, "release") is not None
        or codegen._managed_value_needs_traversal(semantic_type)
    ):
        return value
    kept = codegen._acquire_value(value, semantic_type)
    slot = codegen._entry_alloca(kept.type, "kept_value")
    codegen._builder.store(kept, slot)
    codegen._track_expression_temporary(slot, KeptValue(semantic_type))
    return kept


def release_kept_values(codegen: Any, start: int) -> None:
    """Release the values that the expression temporaries keep after ``start``."""
    for slot, kept in reversed(codegen._expression_temporaries[start:]):
        if isinstance(kept, KeptValue):
            codegen._release_expression_temporary(slot, kept)


def take_kept_value(codegen: Any, start: int) -> bool:
    """Leave the reference of a value that was kept after ``start`` to the code that stores the value."""
    kept = [slot for slot, kind in codegen._expression_temporaries[start:] if isinstance(kind, KeptValue)]
    for slot in kept:
        codegen._forget_expression_temporary(slot)
    return bool(kept)


def release_kept_value(codegen: Any, slot: ir.Value, kept: KeptValue) -> None:
    """Release the value in a slot, and empty the slot for the paths and the loops that meet it again."""
    codegen._release_expression_temporary(codegen._builder.load(slot, name="kept_to_release"), kept.semantic_type)
    codegen._builder.store(ir.Constant(slot.type.pointee, None), slot)
