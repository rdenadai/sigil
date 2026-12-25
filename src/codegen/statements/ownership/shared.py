"""Shared functions that take or release the parts of a large inline value.

A record, a tuple, an `Option` and a `Result` hold their members inline, so code that visits each member at each
place grows with the whole value, which is exponential when records nest. A large value calls one function for
its type and operation instead, and that function calls the functions of its large members.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import GenericType, OptionType, RecordType, ResultType, SemanticType, TupleType, UnionType
from src.codegen.union_typeops import union_member_inline

# Inline code for a value of at most this many parts is as short as the call, its slot and its store.
# A record keeps a larger field in a cell (record_cells.py). C code of `std` writes records with fields of up to 4
# parts at their offsets, such as `ExitStatus` in src/runtime/std/system/process.c, so this is never below 4.
MAX_INLINE_PARTS = 16


def memoized_by_type(method: Callable) -> Callable:
    """Keep the answer of a method for each type: a member type can occur many times in one value."""
    name = method.__name__

    @wraps(method)
    def lookup(self: Any, semantic_type: SemanticType) -> Any:
        answers = self.__dict__.setdefault("_type_answers", {}).setdefault(name, {})
        if semantic_type not in answers:
            answers[semantic_type] = method(self, semantic_type)
        return answers[semantic_type]

    return lookup


def _is_record(semantic_type: object) -> bool:
    return isinstance(semantic_type, RecordType) or (
        isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
    )


class SharedOwnershipCodegenMixin:
    @memoized_by_type
    def _inline_parts(self: Any, semantic_type: SemanticType) -> int:
        """Count the members that a value holds inline, with those of its members."""
        if isinstance(semantic_type, OptionType):
            return 1 + self._inline_parts(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return 1 + self._inline_parts(semantic_type.success) + self._inline_parts(semantic_type.error)
        if isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            return sum(self._inline_parts(element) for element in semantic_type.elements)
        if _is_record(semantic_type):
            fields = self._stored_fields(self._record_layout_name(semantic_type))
            return sum(self._inline_parts(stored) for _, _, stored in fields)
        if isinstance(semantic_type, UnionType):
            return 2 + sum(self._inline_parts(kind) for kind in semantic_type.members if union_member_inline(kind))
        return 1

    def _shares_ownership_code(self, semantic_type: SemanticType) -> bool:
        # A union has code of its own for each operation, which shares that of its members.
        return self._inline_parts(semantic_type) > MAX_INLINE_PARTS and not isinstance(semantic_type, UnionType)

    def _call_ownership(
        self: Any, value: ir.Value, semantic_type: SemanticType, operation: str, builder: ir.IRBuilder | None = None
    ) -> ir.Value:
        """Call the shared function for a value, and return the value that it leaves."""
        builder = builder or self._builder
        instructions = builder.block.instructions
        if operation != "acquire" and instructions and value is instructions[-1] and value.opname == "load":
            builder.call(self._ownership_function(semantic_type, operation), (value.operands[0],))
            return value
        # Nothing runs between the store and the call, so the calls of one function can share a slot.
        slots = self.__dict__.setdefault("_ownership_slots", {})
        key = (builder.function, value.type)
        if key not in slots:
            with builder.goto_entry_block():
                slots[key] = builder.alloca(value.type, name="owned_value")
        builder.store(value, slots[key])
        builder.call(self._ownership_function(semantic_type, operation), (slots[key],))
        changed = operation == "acquire" and self._type_ops_contains_complex(semantic_type)
        return builder.load(slots[key]) if changed else value

    def _release_slot(self: Any, slot: ir.Value, semantic_type: SemanticType, name: str) -> None:
        """Release the value of a variable, without a copy of a large one."""
        if self._type_ops_contains_complex(semantic_type):
            self._release_typeops_value(self._builder.load(slot, name=name), semantic_type)
        elif self._shares_ownership_code(semantic_type):
            self._builder.call(self._ownership_function(semantic_type, "release"), (slot,))
        else:
            self._release_managed(self._builder.load(slot, name=name), semantic_type)

    def _ownership_function(self: Any, semantic_type: SemanticType, operation: str) -> ir.Function:
        pointer = self._llvm_type(semantic_type).as_pointer()
        function = self._new_type_ops_function(f".sigil.owned.{semantic_type}.{operation}", ir.VoidType(), (pointer,))
        if function.blocks:
            return function
        if operation == "acquire":
            function.linkage = "internal"
        saved = self._builder
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        try:
            self._emit_ownership_members(function.args[0], semantic_type, operation)
            self._builder.ret_void()
        finally:
            self._builder = saved
        return function

    def _emit_ownership_members(self: Any, slot: ir.Value, semantic_type: SemanticType, operation: str) -> None:
        if isinstance(semantic_type, OptionType):
            present = self._builder.load(_member(self._builder, slot, 0), name="present")
            with self._builder.if_then(present):
                self._emit_ownership_member(slot, 1, semantic_type.inner, operation)
            return
        if isinstance(semantic_type, ResultType):
            tag = self._builder.load(_member(self._builder, slot, 0), name="tag")
            is_ok = self._builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 1), name="is_ok")
            with self._builder.if_else(is_ok) as (success, error):
                with success:
                    self._emit_ownership_member(slot, 1, semantic_type.success, operation)
                with error:
                    self._emit_ownership_member(slot, 2, semantic_type.error, operation)
            return
        if isinstance(semantic_type, TupleType):
            members = list(enumerate(semantic_type.elements))
        else:
            fields = self._stored_fields(self._record_layout_name(semantic_type))
            members = [(index, stored) for _, index, stored in fields]
        for index, member_type in members:
            self._emit_ownership_member(slot, index, member_type, operation)

    def _emit_ownership_member(
        self: Any, slot: ir.Value, index: int, semantic_type: SemanticType, operation: str
    ) -> None:
        member = _member(self._builder, slot, index)
        if self._shares_ownership_code(semantic_type):
            self._builder.call(self._ownership_function(semantic_type, operation), (member,))
            return
        value = self._builder.load(member, name="member")
        if operation == "retain":
            self._retain_managed(value, semantic_type)
        elif operation == "release":
            self._release_managed(value, semantic_type)
        elif (acquired := self._acquire_value(value, semantic_type)) is not value:
            self._builder.store(acquired, member)


def _member(builder: ir.IRBuilder, slot: ir.Value, index: int) -> ir.Value:
    zero = ir.Constant(ir.IntType(32), 0)
    return builder.gep(slot, [zero, ir.Constant(ir.IntType(32), index)], inbounds=True)
