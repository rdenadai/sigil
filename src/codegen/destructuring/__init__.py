"""Lower irrefutable destructuring bindings."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from llvmlite import ir

from src.analyzer.types import COMPLEX, SemanticType, TupleType
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.codegen.codegen import CodeGenerator


class DestructuringCodegenMixin:
    def _emit_destructuring(self: CodeGenerator, node: ASTNode) -> None:  # type: ignore[misc]
        source, pattern = node.children
        source_type = cast(
            SemanticType, self._substitute_type(self._node_semantic_type(source), self._type_substitutions)
        )
        slots: dict[str, ir.Value] = {}
        if not self._module_initializing:

            def prepare(pattern: ASTNode) -> None:
                if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and pattern.value != "_":
                    name = str(pattern.value)
                    semantic_type = self._substitute_type(
                        self._analysis["node_types"][id(pattern)], self._type_substitutions
                    )
                    llvm_type = self._llvm_type(semantic_type)
                    slot = self._entry_alloca(llvm_type, name)
                    self._builder.store(ir.Constant(llvm_type, None), slot)
                    slots[name] = slot
                else:
                    for child in pattern.children:
                        prepare(child)

            prepare(pattern)
        if (
            pattern.type in {ASTType.STRUCT_PATTERN, ASTType.TUPLE_PATTERN}
            and source.type == ASTType.CLASS_MEMBER_ACCESS
            and not self._member_access_returns_call(source)
            and not source.metadata.get("scalar_temporary_receiver")
        ):
            value = self._emit_member_access(source, borrowed_result=True)
        else:
            value = self._emit_expression(source, source_type)
        transfer = bool(source.metadata.get("owned_typeops_result"))
        remaining = self._bind_destructuring(pattern, value, source_type, slots, transfer=transfer)
        getattr(self, "_pending_tuple_owners", {}).pop(id(source), None)
        if transfer:
            self._forget_expression_temporary(value)
            if self._type_ops_contains_complex(source_type):
                self._release_typeops_value(remaining, source_type)
            else:
                self._release_managed(remaining, source_type)
            return
        if source.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            source = source.metadata["expanded_expression"]
        if not self._junction_expression_is_borrowed(source) or self._member_access_returns_call(source):
            if source.type == ASTType.RECORD_LITERAL:
                self._release_raw_typeops_argument(source, value, source_type)
            elif self._is_raw_typeops_literal(source) and self._type_ops_contains_complex(source_type):
                self._release_raw_typeops_argument(source, value, source_type)
            elif source_type == COMPLEX and not source.metadata.get("owned_typeops_result"):
                self._release_managed(value, source_type)
            else:
                self._release_expression_temporary(value, source_type)

    def _bind_destructuring(  # type: ignore[misc]
        self: CodeGenerator,
        pattern: ASTNode,
        value: ir.Value,
        semantic_type: SemanticType,
        slots: dict[str, ir.Value],
        *,
        transfer: bool = False,
    ) -> ir.Value:
        """Bind selected leaves; on transfer, return the residual value for cleanup."""
        if pattern.type == ASTType.WILDCARD_PATTERN or pattern.value == "_":
            return value
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
            name = str(pattern.value)
            if not transfer:
                value = self._acquire_value(value, semantic_type)
            if self._module_initializing:
                symbol = self._analysis["symbols"][name]
                slot = self.module.globals[symbol.codegen_name]
            else:
                slot = slots[name]
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
                self._track_managed_local(slot, semantic_type)
            self._builder.store(value, slot)
            return ir.Constant(value.type, None) if transfer else value
        if pattern.type == ASTType.TUPLE_PATTERN:
            if not isinstance(semantic_type, TupleType) or semantic_type.variadic:
                raise self._error("Tuple destructuring requires a fixed tuple")
            for index, child in enumerate(pattern.children):
                if child.type == ASTType.REST_PATTERN:
                    if child.value == "_":
                        continue
                    tail_type = TupleType(semantic_type.elements[index:])
                    tail = ir.Constant(self._llvm_type(tail_type), None)
                    for offset in range(len(tail_type.elements)):
                        element = self._builder.extract_value(value, index + offset)
                        tail = self._builder.insert_value(tail, element, offset)
                    remaining = self._bind_destructuring(child, tail, tail_type, slots, transfer=transfer)
                    if transfer:
                        for offset in range(len(tail_type.elements)):
                            value = self._builder.insert_value(
                                value, self._builder.extract_value(remaining, offset), index + offset
                            )
                else:
                    remaining = self._bind_destructuring(
                        child,
                        self._builder.extract_value(value, index),
                        semantic_type.elements[index],
                        slots,
                        transfer=transfer,
                    )
                    if transfer:
                        value = self._builder.insert_value(value, remaining, index)
            return value
        if pattern.type == ASTType.STRUCT_PATTERN:
            layout = self._record_layout_name(semantic_type)
            for field in pattern.children:
                name = str(field.value)
                field_type = cast(SemanticType, self._record_field_types[layout][name])
                index = self._record_fields[layout][name]
                field_value = self._builder.extract_value(value, index)
                remaining = self._bind_destructuring(
                    field.children[0], field_value, field_type, slots, transfer=transfer
                )
                if transfer:
                    value = self._builder.insert_value(value, remaining, index)
        return value
