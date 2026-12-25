"""Narrowed reads of union and Option locals.

The analyzer marks the regions where a local name has a narrower type
(see ``src/analyzer/unions/narrowing.py``). Entering a region points the name
at a view of the member: a slot holding the member read from the declared
local. The view is borrowed; it is neither retained nor released, and it is
valid until the region ends or the local is assigned.

Continuation lowering rewrites statements and drops those marks, so a read of
a narrowed name whose local still holds the declared value takes the member at
the use site instead.
"""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import OptionType, SemanticType, UnionType
from src.analyzer.unions import NarrowedSymbol
from src.codegen.expressions.lifetimes import KEEPS_VALUES, REPLACED_READ, release_kept_values
from src.codegen.union_patterns.matching import UnionMatchCodegenMixin
from src.parser.schema import ASTNode, ASTType


class UnionNarrowingCodegenMixin(UnionMatchCodegenMixin):
    def _narrowing_origins(self: Any) -> dict[int, tuple[ir.Value, SemanticType]]:
        origins = self.__dict__.get("_narrowing_origin_table")
        if origins is None:
            origins = self.__dict__["_narrowing_origin_table"] = {}
            self.__dict__["_ended_narrowing_slots"] = set()
        return origins

    def _apply_narrowing(self: Any, entries) -> None:
        origins = self._narrowing_origins()
        for name, kind in entries:
            slot = self._locals.get(name)
            if slot is None:
                continue
            root_slot, root_type = origins.get(id(slot), (slot, self._local_semantic_types.get(name)))
            if kind is None:
                if root_slot is not slot:
                    self._ended_narrowing_slots.add(id(slot))
                    self._locals[name], self._local_semantic_types[name] = root_slot, root_type
                continue
            kind = self._substitute_type(kind, self._type_substitutions)
            root_type = self._substitute_type(root_type, self._type_substitutions)
            if _is_member_set(kind):
                # Converting to a narrower union costs a switch over every member, so
                # reads convert where they happen instead (see `_unviewed_narrowing`).
                if root_slot is not slot:
                    self._locals[name], self._local_semantic_types[name] = root_slot, root_type
                continue
            member = self._emit_member_value(self._builder.load(root_slot), root_type, kind)
            view = self._entry_alloca(member.type, f"{name}_narrowed")
            self._builder.store(member, view)
            origins[id(view)] = (root_slot, root_type)
            self._locals[name], self._local_semantic_types[name] = view, kind

    def _restore_local_scope(self: Any, saved_scope) -> None:
        super()._restore_local_scope(saved_scope)  # type: ignore[misc]
        ended = self.__dict__.get("_ended_narrowing_slots")
        if not ended:
            return
        # An assignment inside a nested block ended the narrowing for the rest of the region.
        origins = self._narrowing_origins()
        for name, slot in list(self._locals.items()):
            if id(slot) in ended:
                self._locals[name], self._local_semantic_types[name] = origins[id(slot)]

    def _emit_expression(self: Any, node: ASTNode, expected_type: object | None = None) -> ir.Value:
        place = self._enter_source_place(node)
        keeps_values = KEEPS_VALUES in node.metadata
        start = len(self._expression_temporaries)
        value = self._emit_narrowed_expression(node, expected_type)
        if keeps_values:
            release_kept_values(self, start)
        self._source_place = place
        if isinstance(value.type, ir.VoidType):
            # What gives a None can be a call. Its value has no content, and a place that holds one has a byte.
            return ir.Constant(ir.IntType(8), 0)
        return value

    def _emit_narrowed_expression(self: Any, node: ASTNode, expected_type: object | None) -> ir.Value:
        entries = node.metadata.get("narrow_expr")
        if entries is None:
            if node.type == ASTType.TYPE_TEST:
                return self._emit_type_test(node)
            narrowed = self._unviewed_narrowing(node, expected_type)
            if narrowed is not None:
                return self._emit_narrowed_read(node, node.metadata["resolved_symbol"], *narrowed)
            return super()._emit_expression(node, expected_type)  # type: ignore[misc]
        saved = self._save_local_scope()
        self._apply_narrowing(entries)
        try:
            if node.type == ASTType.TYPE_TEST:
                return self._emit_type_test(node)
            return super()._emit_expression(node, expected_type)  # type: ignore[misc]
        finally:
            self._restore_local_scope(saved)

    def _unviewed_narrowing(self: Any, node: ASTNode, expected_type: object | None):
        """Return the declared and narrowed types of a narrowed name read outside a region view."""
        if node.type != ASTType.IDENTIFIER:
            return None
        types = self._narrowed_local_types(str(node.value), node.metadata.get("resolved_symbol"))
        if types is None:
            return None
        declared, narrowed = types
        if expected_type is not None and expected_type != narrowed:
            if isinstance(expected_type, (OptionType, UnionType)) or self._protocol_value_type(expected_type):
                # The widening path reads the name again with no expected type.
                return None
        return declared, narrowed

    def _narrowed_local_types(self: Any, name: str, symbol: object):
        """Return the declared and narrowed types when ``name`` is narrowed but its local holds the declared value."""
        if not isinstance(symbol, NarrowedSymbol) or symbol.original is None:
            return None
        declared = self._substitute_type(symbol.original.type, self._type_substitutions)
        if name in self._locals:
            if self._local_semantic_types.get(name) != declared:
                return None
        elif name not in self._active_captures or self._active_captures[name][1] != declared:
            # A local function reads a captured name from its environment, which holds the declared value.
            return None
        return declared, self._substitute_type(symbol.type, self._type_substitutions)

    def _declared_read(self: Any, node: ASTNode, symbol: NarrowedSymbol, declared: SemanticType) -> ASTNode:
        read = ASTNode(ASTType.IDENTIFIER, node.value, token=node.token, metadata={"resolved_symbol": symbol.original})
        if node.type == ASTType.IDENTIFIER and REPLACED_READ in node.metadata:
            read.metadata[REPLACED_READ] = True
        self._synthetic_node_types[self._keep_synthetic_node(read)] = declared
        return read

    def _emit_narrowed_read(
        self: Any, node: ASTNode, symbol: NarrowedSymbol, declared: SemanticType, narrowed: SemanticType
    ) -> ir.Value:
        value = super()._emit_expression(self._declared_read(node, symbol, declared))  # type: ignore[misc]
        return self._emit_member_value(value, declared, narrowed)

    def _emit_type_test(self: Any, node: ASTNode) -> ir.Value:
        subject = node.children[0]
        symbol = subject.metadata.get("resolved_symbol")
        types = self._narrowed_local_types(str(subject.value), symbol) if subject.type == ASTType.IDENTIFIER else None
        if types is not None:
            # The selected members are members of the declared union too, so test its tag directly.
            read = self._declared_read(subject, symbol, types[0])
            node = ASTNode(node.type, node.value, [read], node.token, node.metadata)
        return super()._emit_type_test(node)

    def _emit_member_access(
        self: Any, node: ASTNode, receiver_override=None, receiver_type_override=None, *args, **kwargs
    ):
        symbol = node.metadata.get("resolved_local_receiver")
        types = None if receiver_override is not None else self._narrowed_local_types(str(node.value), symbol)
        if types is not None:
            receiver_override = self._emit_narrowed_read(node, symbol, *types)
            receiver_type_override = types[1]
        return super()._emit_member_access(node, receiver_override, receiver_type_override, *args, **kwargs)  # type: ignore[misc]

    def _emit_function_block(self: Any, statements, function_name: str, is_main: bool = False) -> bool:
        place = self._source_place
        try:
            return self._emit_narrowed_block(statements, function_name, is_main)
        finally:
            self._source_place = place

    def _emit_narrowed_block(self: Any, statements, function_name: str, is_main: bool) -> bool:
        if not any("narrow_before" in item.metadata or "narrow_after" in item.metadata for item in statements):
            return super()._emit_function_block(statements, function_name, is_main)  # type: ignore[misc]
        for statement in statements:
            self._apply_narrowing(statement.metadata.get("narrow_before", ()))
            if super()._emit_function_block([statement], function_name, is_main):  # type: ignore[misc]
                return True
            self._apply_narrowing(statement.metadata.get("narrow_after", ()))
        return False

    def _emit_assignment(self: Any, node: ASTNode, *, discard: bool = False) -> ir.Value:
        for name in node.metadata.get("narrow_end", ()):
            self._apply_narrowing(((name, None),))
        return super()._emit_assignment(node, discard=discard)  # type: ignore[misc]


def _is_member_set(kind: SemanticType) -> bool:
    """Report a narrowed type that is itself a union, or an Option of one."""
    return isinstance(kind, UnionType) or isinstance(kind, OptionType) and isinstance(kind.inner, UnionType)
