"""Cells for the large fields of a record.

A record holds its fields inline. When a field is large itself, records that nest hold a number of parts that is
exponential in the depth, and LLVM copies each of them. So a record stores a large field as a pointer to a counted
cell, laid out like a value of an enum with one variant (see src/runtime/enums.c). The fields of a record never
change, so its copies share the cell.

Only the place in the record changes. An expression that reads the field has the field itself, loaded from the cell.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, ClassVar

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import CRecordType, HandleType, SemanticType
from src.codegen.statements.ownership.shared import MAX_INLINE_PARTS, memoized_by_type

_POINTER = ir.IntType(8).as_pointer()
_BOOL = ir.IntType(1)
_COUNT = ir.IntType(64)
# The count, the table and the tag, as in an enum.
_HEADER = (_COUNT, _POINTER, _COUNT)


@dataclass(frozen=True, slots=True, eq=False)
class RecordCellType(HandleType):
    """The type of the place of a large field in a record. No expression has it."""

    kind: ClassVar[str] = "cell"
    runtime: ClassVar[str] = "sigil_enum"
    content: SemanticType

    def __init__(self, content: SemanticType) -> None:
        # Types compare by name, so the name is one that no type of a program can have.
        object.__setattr__(self, "name", f"cell of {content}")
        object.__setattr__(self, "content", content)


class RecordCellCodegenMixin:
    @memoized_by_type
    def _stored_field_type(self: Any, field_type: SemanticType) -> SemanticType:
        """Return the type of the place that a record has for a field: the type of the field, or a cell of it."""
        if (
            self._inline_parts(field_type) <= MAX_INLINE_PARTS
            # C code reads a struct inside another at its offset.
            or isinstance(field_type, CRecordType)
            # A borrowed complex has no count, so the code that owns such a value must see each of its parts.
            or self._type_ops_contains_complex(field_type)
            or not self._type_ops_supported(field_type)
        ):
            return field_type
        return RecordCellType(field_type)

    def _stored_fields(self: Any, layout: str) -> Iterator[tuple[str, int, SemanticType]]:
        """Give the name, the index and the stored type of each field."""
        for name, index in self._record_fields[layout].items():
            yield name, index, self._stored_field_type(self._record_field_types[layout][name])

    def _record_field(
        self: Any, value: ir.Value, layout: str, name: str, builder: ir.IRBuilder | None = None
    ) -> ir.Value:
        """Return a field of a record, which still owns it."""
        builder = builder or self._builder
        field = builder.extract_value(value, self._record_fields[layout][name], name=name)
        stored = self._stored_field_type(self._record_field_types[layout][name])
        if not isinstance(stored, RecordCellType):
            return field
        return builder.load(self._cell_content(builder, field, stored), name=f"{name}_content")

    def _with_record_field(self: Any, value: ir.Value, layout: str, name: str, field: ir.Value) -> ir.Value:
        """Return the record with a field, whose reference moves into it."""
        stored = self._stored_field_type(self._record_field_types[layout][name])
        if isinstance(stored, RecordCellType):
            field = self._new_cell(field, stored)
        return self._builder.insert_value(value, field, self._record_fields[layout][name], name=f"record_{name}")

    def _new_cell(self: Any, content: ir.Value, cell: RecordCellType) -> ir.Value:
        """Move an owned value into a new cell."""
        slot = self._entry_alloca(content.type, "cell_content", zero_initialize=False)
        self._builder.store(content, slot)
        return self._builder.call(
            self._enum_runtime("sigil_enum_new", _POINTER, (_POINTER, _COUNT, _POINTER)),
            (self._variant_table(cell.content), ir.Constant(_COUNT, 0), self._builder.bitcast(slot, _POINTER)),
            name="record_cell",
        )

    def _cell_content(self: Any, builder: ir.IRBuilder, cell: ir.Value, kind: RecordCellType) -> ir.Value:
        """Return the address of the content. A record that is all zeros, as in a None, has a zero content."""
        layout = ir.LiteralStructType([*_HEADER, self._llvm_type(kind.content)])
        name = f".sigil.cell.zero.{kind.content}"
        zero = self.module.globals.get(name)
        if not isinstance(zero, ir.GlobalVariable):
            zero = ir.GlobalVariable(self.module, layout, name=name)
            zero.linkage = "private"
            zero.global_constant = True
            zero.initializer = ir.Constant(layout, None)
        is_empty = builder.icmp_unsigned("==", cell, ir.Constant(_POINTER, None))
        address = builder.select(is_empty, zero, builder.bitcast(cell, layout.as_pointer()))
        index = ir.IntType(32)
        return builder.gep(address, [ir.Constant(index, 0), ir.Constant(index, len(_HEADER))], inbounds=True)

    def _cell_content_at(self: Any, builder: ir.IRBuilder, address: ir.Value, kind: RecordCellType) -> ir.Value:
        """Return the address of the content of the cell that a place holds."""
        cell = builder.load(builder.bitcast(address, _POINTER.as_pointer()), name="cell")
        return self._cell_content(builder, cell, kind)

    def _emit_type_ops_callbacks(self: Any, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        if not isinstance(semantic_type, RecordCellType):
            return super()._emit_type_ops_callbacks(semantic_type)  # type: ignore[misc]
        if (known := self._type_ops_callbacks_cache.get(semantic_type)) is not None:
            return known
        content = self._emit_type_ops_callbacks(semantic_type.content)
        none = ir.VoidType()
        callbacks: list[ir.Function] = []
        # The content is frozen like every field, so a copy is a reference to the same cell.
        for operation, returns, count in (
            ("copy", none, 2),
            ("retain", none, 1),
            ("release", none, 1),
            ("freeze", _BOOL, 1),
            ("equal", _BOOL, 2),
            ("hash", _COUNT, 1),
            ("content_equal", _BOOL, 2),
        ):
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.{operation}", returns, (_POINTER,) * count
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            if returns is none:
                cell = builder.load(builder.bitcast(function.args[-1], _POINTER.as_pointer()))
                if operation == "copy":
                    builder.store(cell, builder.bitcast(function.args[0], _POINTER.as_pointer()))
                builder.call(
                    self._managed_runtime(semantic_type, "release" if operation == "release" else "retain"), (cell,)
                )
                builder.ret_void()
            else:
                places = [
                    builder.bitcast(self._cell_content_at(builder, place, semantic_type), _POINTER)
                    for place in function.args
                ]
                builder.ret(builder.call(content[len(callbacks)], places))
            callbacks.append(function)
        self._type_ops_callbacks_cache[semantic_type] = tuple(callbacks)
        return tuple(callbacks)


__all__ = ["RecordCellCodegenMixin", "RecordCellType"]
