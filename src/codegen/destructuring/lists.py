"""Match lowering for list patterns."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    CollectionType,
)
from src.parser.schema import ASTType


class ListPatternCodegenMixin:
    def _list_pattern_element(self, value, index: int, element_type):
        pointer = ir.IntType(8).as_pointer()
        storage = self._entry_alloca(self._collection_element_llvm_type(element_type), "match_list_element")  # type: ignore[attr-defined]
        runtime = self.module.globals.get("sigil_list_get") or ir.Function(  # type: ignore[attr-defined]
            self.module,  # type: ignore[attr-defined]
            ir.FunctionType(ir.IntType(8), (pointer, ir.IntType(64), pointer)),
            name="sigil_list_get",
        )
        status = self._builder.call(runtime, (value, ir.Constant(ir.IntType(64), index), self._void_pointer(storage)))  # type: ignore[attr-defined]
        self._trap_on_runtime_failure(status, "match_list_element")  # type: ignore[attr-defined]
        element = self._builder.load(storage)
        return self._builder.trunc(element, ir.IntType(1)) if element_type == BOOL else element

    def _release_list_pattern_element(self, value, element_type):
        if self._type_ops_contains_complex(element_type):  # type: ignore[attr-defined]
            self._release_typeops_value(value, element_type)  # type: ignore[attr-defined]
        else:
            self._release_managed(value, element_type)

    def _emit_list_match_pattern(self, pattern, value, semantic_type):
        if not isinstance(semantic_type, CollectionType) or not semantic_type.name.startswith("list["):
            raise self._error("List pattern requires a list subject")
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_list_len") or ir.Function(  # type: ignore[attr-defined]
            self.module,  # type: ignore[attr-defined]
            ir.FunctionType(ir.IntType(64), (pointer,)),
            name="sigil_list_len",
        )
        has_rest = bool(pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN)
        prefix = len(pattern.children) - int(has_rest)
        length = self._builder.call(runtime, (value,), name="match_list_length")
        enough = self._builder.icmp_unsigned(">=" if has_rest else "==", length, ir.Constant(ir.IntType(64), prefix))
        tested = [
            (index, child)
            for index, child in enumerate(pattern.children[:prefix])
            if child.type not in {ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN}
        ]
        if not tested:
            return enough
        match_block = self._builder.function.append_basic_block("match_list_check")
        short_block = self._builder.function.append_basic_block("match_list_short")
        merge_block = self._builder.function.append_basic_block("match_list_checked")
        self._builder.cbranch(enough, match_block, short_block)
        self._builder.position_at_end(match_block)
        result = ir.Constant(ir.IntType(1), 1)
        for index, child in tested:
            element = self._list_pattern_element(value, index, semantic_type.element)
            matched = self._emit_match_pattern(child, element, semantic_type.element)
            self._release_list_pattern_element(element, semantic_type.element)
            result = self._builder.and_(result, matched)
        matched_block = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(short_block)
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        phi = self._builder.phi(ir.IntType(1), name="match_list_result")
        phi.add_incoming(result, matched_block)
        phi.add_incoming(ir.Constant(ir.IntType(1), 0), short_block)
        return phi

    def _emit_list_match_bindings(self, pattern, value, semantic_type):
        for index, child in enumerate(pattern.children):
            if child.type == ASTType.REST_PATTERN:
                if child.value == "_":
                    continue
                tail = self._list_pattern_tail(value, index)
                self._define_match_binding(str(child.value), tail, semantic_type)
                self._release_managed(tail, semantic_type)
            elif self._pattern_binding_names(child):
                element = self._list_pattern_element(value, index, semantic_type.element)
                self._emit_match_bindings(child, element, semantic_type.element)
                self._release_list_pattern_element(element, semantic_type.element)

    def _list_pattern_tail(self, value, index: int):
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_list_tail") or ir.Function(  # type: ignore[attr-defined]
            self.module,  # type: ignore[attr-defined]
            ir.FunctionType(pointer, (pointer, ir.IntType(64))),
            name="sigil_list_tail",
        )
        return self._builder.call(runtime, (value, ir.Constant(ir.IntType(64), index)), name="match_list_tail")
