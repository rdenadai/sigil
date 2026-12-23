"""Result and try expression lowering."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import NONE, ResultType, SemanticType, UnionType
from src.parser.schema import ASTNode


class ResultCodegenMixin:
    def _emit_try_expression(self, node: ASTNode, semantic_type: object) -> ir.Value:
        source_node = node.children[0]
        source_type = self._analysis["node_types"].get(id(source_node))
        source_type = self._substitute_type(source_type, self._type_substitutions)  # type: ignore[attr-defined]
        if not isinstance(source_type, ResultType):
            raise self._error("try expression requires a Result value")
        handler = getattr(self, "_active_try_handler", None)
        error_exit = self._cps_error_exit  # type: ignore[attr-defined]
        suspends = error_exit is not None and error_exit[0] is self._builder.function  # type: ignore[attr-defined]
        return_type = self._cps_return_type if suspends else getattr(self, "_current_return_type", None)  # type: ignore[attr-defined]
        if not isinstance(return_type, ResultType) and (handler is None or handler.get("dispatch") is None):
            if getattr(self, "_cps_clause_result_type", None) is not None:
                raise self._error("try in a handler clause requires a catch for every error; or match the Result")  # type: ignore[attr-defined]
            raise self._error("try expression requires a Result return type")

        result = self._emit_expression(source_node)
        source_temporaries = list(getattr(self, "_expression_temporaries", []))
        source_tracked = any(value is result for value, _ in source_temporaries)
        raw_source = self._is_raw_typeops_literal(source_node)  # type: ignore[attr-defined]
        tag = self._builder.extract_value(result, 0, name="try_tag")
        is_ok = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1), name="try_is_ok")
        success_block = self._builder.function.append_basic_block("try_success")
        error_block = self._builder.function.append_basic_block("try_error")
        merge_block = self._builder.function.append_basic_block("try_merge")
        self._builder.cbranch(is_ok, success_block, error_block)

        self._builder.position_at_end(success_block)
        success_value = self._builder.extract_value(result, 1, name="try_success_value")
        success_value = self._coerce_option_payload(success_value, semantic_type, source_type=source_type.success)
        owned_success = self._type_ops_contains_complex(semantic_type)  # type: ignore[attr-defined]
        transfer_success = owned_success and source_tracked and source_type.success == semantic_type
        if owned_success:
            if not transfer_success:
                success_value = self._acquire_value(success_value, semantic_type)  # type: ignore[attr-defined]
            if raw_source:
                self._release_raw_typeops_argument(source_node, result, source_type)  # type: ignore[attr-defined]
        elif source_tracked or self._junction_expression_is_borrowed(source_node):  # type: ignore[attr-defined]
            self._retain_managed(success_value, semantic_type)
        success_end = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(error_block)
        error_value = self._builder.extract_value(result, 2, name="try_error_value")
        borrowed_source = self._junction_expression_is_borrowed(source_node)  # type: ignore[attr-defined]
        handler = getattr(self, "_active_try_handler", None)
        error_target = (
            handler["error_type"] if handler is not None and handler.get("dispatch") is not None else return_type.error
        )
        transfer_error = source_tracked and source_type.error == error_target
        if transfer_error:
            self._forget_expression_temporary(result)  # type: ignore[attr-defined]
        elif source_tracked or borrowed_source or raw_source:
            if self._type_ops_contains_complex(source_type.error):  # type: ignore[attr-defined]
                error_value = self._acquire_value(error_value, source_type.error)  # type: ignore[attr-defined]
            else:
                self._retain_managed(error_value, source_type.error)  # type: ignore[attr-defined]
        if raw_source:
            self._release_raw_typeops_argument(source_node, result, source_type)  # type: ignore[attr-defined]
        self._drain_expression_temporaries()
        self._release_active_lambda_parameters()
        self._release_superseded_finally_values(handler)  # type: ignore[attr-defined]
        self._close_task_scopes()  # type: ignore[attr-defined]
        if handler is not None and handler.get("dispatch") is not None:
            error_value = self._widen_error(error_value, source_type.error, handler["error_type"])
            self._unwind_to_handler(handler)  # type: ignore[attr-defined]
            self._builder.store(error_value, handler["error_slot"])
            self._builder.branch(handler["dispatch"])
        elif suspends:
            self._emit_cps_error(error_value, source_type.error)  # type: ignore[attr-defined]
        else:
            error_value = self._widen_error(error_value, source_type.error, return_type.error)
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
        if semantic_type == NONE:
            # None has no LLVM value type; its Result payload is the i8 placeholder.
            setattr(self, "_expression_temporaries", source_temporaries)
            return ir.Constant(ir.IntType(8), 0)
        if transfer_success:
            source_temporaries = [(value, kind) for value, kind in source_temporaries if value is not result]
        setattr(self, "_expression_temporaries", source_temporaries)
        result_value = self._builder.phi(self._llvm_type(semantic_type), name="try_value")
        result_value.add_incoming(success_value, success_end)
        tracked_success = (
            owned_success
            or source_tracked
            and (
                self._managed_runtime(semantic_type, "release") is not None  # type: ignore[attr-defined]
                or self._managed_value_needs_traversal(semantic_type)  # type: ignore[attr-defined]
            )
        )
        if tracked_success:
            node.metadata["owned_typeops_result"] = True
            self._track_expression_temporary(result_value, semantic_type)  # type: ignore[attr-defined]
        else:
            node.metadata.pop("owned_typeops_result", None)
        return result_value

    def _widen_error(self, error: ir.Value, source: SemanticType, target: SemanticType) -> ir.Value:
        """Convert an owned error to the type of the `catch` or function that receives it, and own the result."""
        if source == target or not isinstance(target, UnionType):
            return self._coerce_option_payload(error, target, source_type=source)
        widened = self._prepare_destructuring_assignment_value(error, source, target)  # type: ignore[attr-defined]
        if self._type_ops_contains_complex(source):  # type: ignore[attr-defined]
            self._release_typeops_value(error, source)  # type: ignore[attr-defined]
        else:
            self._release_managed(error, source)  # type: ignore[attr-defined]
        return widened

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
