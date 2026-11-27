"""Result and try expression lowering."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import ResultType
from src.parser.schema import ASTNode, ASTType


class ResultCodegenMixin:
    def _emit_try_expression(self, node: ASTNode, semantic_type: object) -> ir.Value:
        source_node = node.children[0]
        source_type = self._analysis["node_types"].get(id(source_node))
        if not isinstance(source_type, ResultType):
            raise self._error("try expression requires a Result value")
        return_type = getattr(self, "_current_return_type", None)
        handler = getattr(self, "_active_try_handler", None)
        if not isinstance(return_type, ResultType) and (handler is None or handler.get("dispatch") is None):
            raise self._error("try expression requires a Result return type")

        result = self._emit_expression(source_node)
        tag = self._builder.extract_value(result, 0, name="try_tag")
        is_ok = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1), name="try_is_ok")
        success_block = self._builder.function.append_basic_block("try_success")
        error_block = self._builder.function.append_basic_block("try_error")
        merge_block = self._builder.function.append_basic_block("try_merge")
        self._builder.cbranch(is_ok, success_block, error_block)

        self._builder.position_at_end(success_block)
        success_value = self._builder.extract_value(result, 1, name="try_success_value")
        success_value = self._coerce_option_payload(success_value, semantic_type, source_type=source_type.success)
        if source_node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._retain_managed(success_value, semantic_type)
        success_end = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(error_block)
        error_value = self._builder.extract_value(result, 2, name="try_error_value")
        self._drain_expression_temporaries()
        self._release_active_lambda_parameters()
        if handler is not None and handler.get("dispatch") is not None:
            error_value = self._coerce_option_payload(error_value, handler["error_type"], source_type=source_type.error)
            if source_node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                self._retain_managed(error_value, source_type.error)
            catch_snapshot = handler.get("catch_snapshot")
            if catch_snapshot is not None:
                self._release_tracked_since(catch_snapshot)
            self._builder.store(error_value, handler["error_slot"])
            self._builder.branch(handler["dispatch"])
        else:
            error_value = self._coerce_option_payload(error_value, return_type.error, source_type=source_type.error)
            if source_node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                self._retain_managed(error_value, source_type.error)
            propagated = ir.Constant(self._llvm_type(return_type), None)
            propagated = self._builder.insert_value(propagated, ir.Constant(ir.IntType(8), 0), 0)
            propagated = self._builder.insert_value(propagated, error_value, 2)
            self._release_lists()
            if self._builder.function.name == "main":
                self._builder.ret(self._main_result_status(propagated))
            elif getattr(self, "_current_effect_signature", None) is not None:
                outcome = ir.Constant(self._effect_outcome_type(return_type), None)
                self._builder.ret(self._builder.insert_value(outcome, propagated, 1))
            else:
                self._builder.ret(propagated)

        self._builder.position_at_end(merge_block)
        result_value = self._builder.phi(self._llvm_type(semantic_type), name="try_value")
        result_value.add_incoming(success_value, success_end)
        return result_value

    def _coerce_result_value(self, value: ir.Value, source_type: ResultType, target_type: ResultType) -> ir.Value:
        target_llvm = self._llvm_type(target_type)
        tag = self._builder.extract_value(value, 0, name="result_source_tag")
        success_block = self._builder.function.append_basic_block("coerce_result_success")
        error_block = self._builder.function.append_basic_block("coerce_result_error")
        merge_block = self._builder.function.append_basic_block("coerce_result_merge")
        is_ok = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1))
        self._builder.cbranch(is_ok, success_block, error_block)

        self._builder.position_at_end(success_block)
        success_payload = self._builder.extract_value(value, 1, name="result_source_success")
        success_payload = self._coerce_option_payload(
            success_payload, target_type.success, source_type=source_type.success
        )
        success_result = ir.Constant(target_llvm, None)
        success_result = self._builder.insert_value(success_result, ir.Constant(ir.IntType(8), 1), 0)
        success_result = self._builder.insert_value(success_result, success_payload, 1)
        success_end = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(error_block)
        error_payload = self._builder.extract_value(value, 2, name="result_source_error")
        error_payload = self._coerce_option_payload(error_payload, target_type.error, source_type=source_type.error)
        error_result = ir.Constant(target_llvm, None)
        error_result = self._builder.insert_value(error_result, ir.Constant(ir.IntType(8), 0), 0)
        error_result = self._builder.insert_value(error_result, error_payload, 2)
        error_end = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(merge_block)
        result = self._builder.phi(target_llvm, name="coerced_result")
        result.add_incoming(success_result, success_end)
        result.add_incoming(error_result, error_end)
        return result
