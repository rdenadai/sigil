"""Enum values: construction, text, and match patterns.

A value is one pointer to a counted cell, laid out in src/runtime/enums.c. Its fields have the layout and the type
operations of the hidden record of the variant.
"""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import EnumType, OptionType, SemanticType
from src.parser.schema import ASTNode, ASTType

_POINTER = ir.IntType(8).as_pointer()
_COUNT = ir.IntType(64)
# The count, the table and the tag of a cell; the fields follow.
_HEADER = ir.LiteralStructType([_COUNT, _POINTER, _COUNT])
_WHOLE_FIELD_PATTERNS = {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN}


class EnumCodegenMixin:
    def _emit_record_literal(self: Any, node: ASTNode, semantic_type: object) -> ir.Value:
        if "." not in str(node.value):  # Only a variant has a qualified name.
            return super()._emit_record_literal(node, semantic_type)  # type: ignore[misc]
        enum = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        assert isinstance(enum, EnumType)
        name = str(node.value).rpartition(".")[2]
        tag = list(enum.symbol.variants).index(name)
        node.metadata.pop("owned_typeops_result", None)
        if not node.children and not enum.symbol.variants[name].fields:
            return self._unit_variant(tag)
        record = enum.variant(name)
        literal = ASTNode(ASTType.RECORD_LITERAL, name, node.children, node.token)
        fields = super()._emit_record_literal(literal, record)  # type: ignore[misc]
        getattr(self, "_pending_tuple_owners", {}).pop(id(literal), None)
        fields = self._own_expression_result(literal, fields, record)
        slot = self._entry_alloca(fields.type, "enum_fields")
        self._builder.store(fields, slot)
        value = self._builder.call(
            self._enum_runtime("sigil_enum_new", _POINTER, (_POINTER, _COUNT, _POINTER)),
            (self._variant_table(record), ir.Constant(_COUNT, tag), self._builder.bitcast(slot, _POINTER)),
            name="enum_value",
        )
        node.metadata["owned_typeops_result"] = True
        self._track_expression_temporary(value, enum)
        return value

    def _record_literal_type(self: Any, node: ASTNode) -> SemanticType | None:
        """Return the record type whose fields a literal gives: its own, or that of its variant."""
        kind = self._node_semantic_type(node)
        if kind is None:
            return None
        if self._type_substitutions:
            kind = self._substitute_type(kind, self._type_substitutions)
        return kind.variant(str(node.value).rpartition(".")[2]) if isinstance(kind, EnumType) else kind

    def _unit_variant(self: Any, tag: int) -> ir.Constant:
        """Return the static cell of a variant without fields; its count 0 keeps it for ever."""
        name = f".sigil.enum.unit.{tag}"
        cell = self.module.globals.get(name)
        if not isinstance(cell, ir.GlobalVariable):
            cell = ir.GlobalVariable(self.module, _HEADER, name=name)
            cell.linkage = "private"
            cell.global_constant = True
            cell.initializer = ir.Constant(_HEADER, [0, None, tag])
        return cell.bitcast(_POINTER)

    def _emit_variant_at(self: Any, builder: ir.IRBuilder, kind: EnumType, place: ir.Value) -> ir.Value:
        """Return the variant without fields in a place, as an Option that is None for any other place."""
        possible, found = kind.variants(), ir.Constant(_POINTER, None)
        tags = [tag for tag, name in enumerate(kind.symbol.variants) if name in possible]
        for index, tag in enumerate(tags):
            here = builder.icmp_signed("==", place, ir.Constant(place.type, index))
            found = builder.select(here, self._unit_variant(tag), found)
        option = ir.Constant(self._llvm_type(OptionType(kind)), ir.Undefined)
        option = builder.insert_value(option, builder.icmp_unsigned("!=", found, ir.Constant(_POINTER, None)), 0)
        return builder.insert_value(option, found, 1)

    def _variant_table(self: Any, record: SemanticType) -> ir.Constant:
        name = f".sigil.enum.table.{record}"
        table = self.module.globals.get(name)
        if not isinstance(table, ir.GlobalVariable):
            destroy = self._enum_runtime("sigil_enum_destroy", ir.VoidType(), (_POINTER,))
            entries = [destroy, self._type_ops_descriptor(record, allow_complex=True)]
            table = ir.GlobalVariable(self.module, ir.ArrayType(_POINTER, 2), name=name)
            table.linkage = "private"
            table.global_constant = True
            table.initializer = ir.Constant(table.value_type, [entry.bitcast(_POINTER) for entry in entries])
        return table.bitcast(_POINTER)

    def _enum_runtime(self: Any, name: str, returns: ir.Type, parameters: tuple[ir.Type, ...]) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(returns, parameters), name=name
        )

    @staticmethod
    def _enum_tag(builder: ir.IRBuilder, value: ir.Value) -> ir.Value:
        header = builder.bitcast(value, _HEADER.as_pointer())
        index = ir.IntType(32)
        return builder.load(builder.gep(header, [ir.Constant(index, 0), ir.Constant(index, 2)]), name="enum_tag")

    def _enum_fields(self: Any, builder: ir.IRBuilder, value: ir.Value, record: SemanticType) -> ir.Value:
        """Return the address of the fields of a value whose variant is known."""
        address = builder.gep(builder.bitcast(value, _HEADER.as_pointer()), [ir.Constant(ir.IntType(32), 1)])
        return builder.bitcast(address, self._record_llvm_type(record).as_pointer(), name="enum_fields")

    # Text.

    def _write_enum_text(self: Any, builder: ir.IRBuilder, kind: EnumType, address: ir.Value) -> None:
        value = builder.load(builder.bitcast(address, _POINTER.as_pointer()))
        done = builder.append_basic_block("done")
        switch = builder.switch(self._enum_tag(builder, value), done)
        possible = kind.variants()
        for tag, (name, variant) in enumerate(kind.symbol.variants.items()):
            if name not in possible:
                continue
            block = builder.append_basic_block("variant")
            switch.add_case(ir.Constant(_COUNT, tag), block)
            builder.position_at_end(block)
            if variant.fields:
                record = kind.variant(name)
                self._write_part(builder, record, self._enum_fields(builder, value, record))
            else:
                self._put_text(builder, name)
            builder.branch(done)
        builder.position_at_end(done)

    # Match patterns.

    @staticmethod
    def _variant_record(pattern: ASTNode, semantic_type: object) -> SemanticType | None:
        name = pattern.metadata.get("enum_variant")
        return semantic_type.variant(name) if name is not None and isinstance(semantic_type, EnumType) else None

    def _variant_fields(self: Any, value: ir.Value, record: SemanticType) -> ir.Value:
        return self._builder.load(self._enum_fields(self._builder, value, record), name="variant_fields")

    def _emit_match_pattern(self: Any, pattern: ASTNode, value: ir.Value, semantic_type) -> ir.Value:
        record = self._variant_record(pattern, semantic_type)
        if record is None:
            return super()._emit_match_pattern(pattern, value, semantic_type)  # type: ignore[misc]
        builder = self._builder
        tag = list(semantic_type.symbol.variants).index(pattern.metadata["enum_variant"])
        matched = builder.icmp_unsigned("==", self._enum_tag(builder, value), ir.Constant(_COUNT, tag))
        if all(not field.children or field.children[0].type in _WHOLE_FIELD_PATTERNS for field in pattern.children):
            return matched
        # The fields exist only once the variant is known.
        fields_block = builder.function.append_basic_block("variant_pattern")
        merge = builder.function.append_basic_block("variant_merge")
        mismatch = builder.block
        builder.cbranch(matched, fields_block, merge)
        builder.position_at_end(fields_block)
        fields = self._variant_fields(value, record)
        fields_matched = super()._emit_match_pattern(pattern, fields, record)  # type: ignore[misc]
        fields_end = builder.block
        builder.branch(merge)
        builder.position_at_end(merge)
        result = builder.phi(ir.IntType(1), name="variant_matched")
        result.add_incoming(ir.Constant(ir.IntType(1), 0), mismatch)
        result.add_incoming(fields_matched, fields_end)
        return result

    def _emit_match_bindings(self: Any, pattern: ASTNode, value: ir.Value, semantic_type) -> None:
        record = self._variant_record(pattern, semantic_type)
        if record is not None:
            if not self._pattern_binding_names(pattern):
                return
            value, semantic_type = self._variant_fields(value, record), record
        super()._emit_match_bindings(pattern, value, semantic_type)  # type: ignore[misc]

    def _owned_match_binding(self: Any, pattern: ASTNode, name: str, value: ir.Value, semantic_type):
        record = self._variant_record(pattern, semantic_type)
        if record is not None:
            value, semantic_type = self._variant_fields(value, record), record
        return super()._owned_match_binding(pattern, name, value, semantic_type)  # type: ignore[misc]

    def _match_binding_type(self: Any, pattern: ASTNode, name: str, semantic_type):
        record = self._variant_record(pattern, semantic_type)
        return super()._match_binding_type(pattern, name, record or semantic_type)  # type: ignore[misc]


__all__ = ["EnumCodegenMixin"]
