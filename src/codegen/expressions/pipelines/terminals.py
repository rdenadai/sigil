"""Lazy iterator pipeline terminal lowering."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import FunctionType
from src.parser.schema import ASTNode, ASTType


class PipelineTerminalsCodegenMixin:
    def _emit_builtin_to_list(self, node: ASTNode) -> ir.Value:
        source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
        element_type = iterator_type.element
        result_type = self._node_semantic_type(node)
        result_llvm = self._llvm_type(result_type)
        element_llvm = self._llvm_type(element_type)
        list_runtime = self.module.globals.get("sigil_list_new") or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64)),
            ),
            name="sigil_list_new",
        )
        empty_list = self._builder.call(
            list_runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element_type)),
                ir.Constant(ir.IntType(8).as_pointer(), None),
                ir.Constant(ir.IntType(64), 0),
            ),
            name="to_list_result",
        )
        allocation_error_block = self._builder.function.append_basic_block("to_list_allocation_error")
        allocation_ok_block = self._builder.function.append_basic_block("to_list_allocated")
        list_allocated = self._builder.icmp_unsigned(
            "!=", empty_list, ir.Constant(ir.IntType(8).as_pointer(), None), name="to_list_allocated"
        )
        self._builder.cbranch(list_allocated, allocation_ok_block, allocation_error_block)
        self._builder.position_at_end(allocation_error_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(allocation_ok_block)
        output = self._builder.alloca(element_llvm, name="to_list_output")
        cond_block = self._builder.function.append_basic_block("to_list_cond")
        body_block = self._builder.function.append_basic_block("to_list_body")
        success_block = self._builder.function.append_basic_block("to_list_success")
        error_block = self._builder.function.append_basic_block("to_list_error")
        append_error_block = self._builder.function.append_basic_block("to_list_append_error")
        merge_block = self._builder.function.append_basic_block("to_list_merge")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        runtime = self.module.globals.get("sigil_iterator_next") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer())),
            name="sigil_iterator_next",
        )
        status = self._builder.call(runtime, (source, self._void_pointer(output)), name="to_list_status")
        yielded = self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 1))
        failed = self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 2))
        status_block = self._builder.function.append_basic_block("to_list_status")
        self._builder.cbranch(yielded, body_block, status_block)
        self._builder.position_at_end(status_block)
        self._builder.cbranch(failed, error_block, success_block)
        self._builder.position_at_end(body_block)
        append_runtime = self.module.globals.get("sigil_list_append") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer())),
            name="sigil_list_append",
        )
        appended = self._builder.call(append_runtime, (empty_list, self._void_pointer(output)), name="to_list_append")
        self._release_managed(self._builder.load(output), element_type)
        append_ok = self._builder.icmp_unsigned("==", appended, ir.Constant(ir.IntType(8), 1))
        self._builder.cbranch(append_ok, cond_block, append_error_block)
        self._builder.position_at_end(success_block)
        success = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 1), 0)
        success = self._builder.insert_value(success, empty_list, 1)
        success_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(error_block)
        self._builder.call(
            self.module.globals.get("sigil_list_release")
            or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_list_release"
            ),
            (empty_list,),
        )
        self._builder.position_at_end(append_error_block)
        self._builder.call(
            self.module.globals.get("sigil_list_release")
            or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_list_release"
            ),
            (empty_list,),
        )
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(error_block)
        error_runtime = self.module.globals.get("sigil_pipeline_error") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
            name="sigil_pipeline_error",
        )
        error = self._builder.bitcast(self._builder.call(error_runtime, (source,)), self._llvm_type(result_type.error))
        failure = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 0), 0)
        failure = self._builder.insert_value(failure, error, 2)
        failure_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        result = self._builder.phi(result_llvm, name="to_list_result_value")
        result.add_incoming(success, success_end)
        result.add_incoming(failure, failure_end)
        if owns_source:
            self._release_expression_temporary(source, iterator_type)  # type: ignore[attr-defined]
        return result

    def _emit_builtin_reduce(self, node: ASTNode) -> ir.Value:
        spread_arguments = node.metadata.get("builtin_spread_arguments")
        temporaries = []
        if spread_arguments is not None:
            source, iterator_type, owns_source, trailing, temporaries = self._emit_spread_adapter_arguments(node)  # type: ignore[attr-defined]
            seed, callback = trailing
            accumulator_type = self._node_semantic_type(spread_arguments[1])  # type: ignore[attr-defined]
            callback_type = self._node_semantic_type(spread_arguments[2])  # type: ignore[attr-defined]
            seed = self._acquire_value(seed, accumulator_type)  # type: ignore[attr-defined]
        else:
            source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
            accumulator_type = self._analysis["node_types"][id(node.children[1])]
            callback_type = self._analysis["node_types"][id(node.children[2])]
        if isinstance(callback_type, FunctionType) and callback_type.effects - {"Blocking"}:
            raise self._error("Continuation lowering does not support effectful reduce callbacks")
        result_type = self._node_semantic_type(node)
        result_llvm = self._llvm_type(result_type)
        accumulator_llvm = self._llvm_type(accumulator_type)
        element_llvm = self._llvm_type(iterator_type.element)
        accumulator = self._builder.alloca(accumulator_llvm, name="reduce_accumulator")
        if spread_arguments is None:
            seed = self._emit_expression(node.children[1], accumulator_type)
        if spread_arguments is not None:
            pass
        elif node.children[1].metadata.get("owned_typeops_result"):
            self._forget_expression_temporary(seed)  # type: ignore[attr-defined]
        elif self._type_ops_contains_complex(accumulator_type):  # type: ignore[attr-defined]
            source_seed = seed
            seed = self._acquire_value(seed, accumulator_type)  # type: ignore[attr-defined]
            if self._is_raw_typeops_literal(node.children[1]):  # type: ignore[attr-defined]
                self._release_raw_typeops_argument(node.children[1], source_seed, accumulator_type)  # type: ignore[attr-defined]
        elif self._junction_expression_is_borrowed(node.children[1]):  # type: ignore[attr-defined]
            self._retain_managed(seed, accumulator_type)  # type: ignore[attr-defined]
        tracked_seed = (
            self._type_ops_contains_complex(accumulator_type)  # type: ignore[attr-defined]
            or self._managed_runtime(accumulator_type, "release") is not None  # type: ignore[attr-defined]
            or self._managed_value_needs_traversal(accumulator_type)  # type: ignore[attr-defined]
        )  # type: ignore[attr-defined]
        if tracked_seed:
            self._track_expression_temporary(seed, accumulator_type)  # type: ignore[attr-defined]
        self._builder.store(seed, accumulator)
        if spread_arguments is None:
            callback = self._emit_expression(node.children[2], callback_type)
        if tracked_seed:
            self._forget_expression_temporary(seed)  # type: ignore[attr-defined]
        callback_function = self._builder.extract_value(callback, 0, name="reduce_callback_function")
        callback_environment = self._builder.extract_value(callback, 1, name="reduce_callback_environment")
        output = self._builder.alloca(element_llvm, name="reduce_output")
        cond_block = self._builder.function.append_basic_block("reduce_cond")
        body_block = self._builder.function.append_basic_block("reduce_body")
        success_block = self._builder.function.append_basic_block("reduce_success")
        error_block = self._builder.function.append_basic_block("reduce_error")
        merge_block = self._builder.function.append_basic_block("reduce_merge")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        runtime = self.module.globals.get("sigil_iterator_next") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer())),
            name="sigil_iterator_next",
        )
        status = self._builder.call(runtime, (source, self._void_pointer(output)), name="reduce_status")
        yielded = self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 1))
        failed = self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 2))
        status_block = self._builder.function.append_basic_block("reduce_status")
        self._builder.cbranch(yielded, body_block, status_block)
        self._builder.position_at_end(status_block)
        self._builder.cbranch(failed, error_block, success_block)
        self._builder.position_at_end(body_block)
        callback_signature = ir.FunctionType(
            accumulator_llvm, (ir.IntType(8).as_pointer(), accumulator_llvm, element_llvm)
        )
        callee = self._builder.bitcast(callback_function, callback_signature.as_pointer())
        next_value = self._builder.call(
            callee,
            (callback_environment, self._builder.load(accumulator), self._builder.load(output)),
            name="reduce_next",
        )
        self._release_managed(self._builder.load(output), iterator_type.element)
        if self._type_ops_contains_complex(accumulator_type):  # type: ignore[attr-defined]
            self._release_typeops_value(self._builder.load(accumulator), accumulator_type)  # type: ignore[attr-defined]
        else:
            self._release_managed(self._builder.load(accumulator), accumulator_type)
        self._builder.store(next_value, accumulator)
        self._builder.branch(cond_block)
        self._builder.position_at_end(success_block)
        success = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 1), 0)
        success = self._builder.insert_value(success, self._builder.load(accumulator), 1)
        success_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(error_block)
        if self._type_ops_contains_complex(accumulator_type):  # type: ignore[attr-defined]
            self._release_typeops_value(self._builder.load(accumulator), accumulator_type)  # type: ignore[attr-defined]
        else:
            self._release_managed(self._builder.load(accumulator), accumulator_type)
        error_runtime = self.module.globals.get("sigil_pipeline_error") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
            name="sigil_pipeline_error",
        )
        error = self._builder.bitcast(self._builder.call(error_runtime, (source,)), self._llvm_type(result_type.error))
        failure = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 0), 0)
        failure = self._builder.insert_value(failure, error, 2)
        failure_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        result = self._builder.phi(result_llvm, name="reduce_result")
        result.add_incoming(success, success_end)
        result.add_incoming(failure, failure_end)
        if spread_arguments is None and (
            node.children[2].metadata.get("owned_typeops_result")
            or node.children[2].type
            not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
            }
        ):
            self._release_expression_temporary(callback, callback_type)  # type: ignore[attr-defined]
        if owns_source:
            self._release_expression_temporary(source, iterator_type)  # type: ignore[attr-defined]
        self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
        return self._mark_owned_typeops_result(node, result)  # type: ignore[attr-defined]

    def _emit_builtin_each(self, node: ASTNode) -> ir.Value:
        spread_arguments = node.metadata.get("builtin_spread_arguments")
        temporaries = []
        if spread_arguments is not None:
            source, iterator_type, owns_source, trailing, temporaries = self._emit_spread_adapter_arguments(node)  # type: ignore[attr-defined]
            callback = trailing[0]
            callback_type = self._node_semantic_type(spread_arguments[1])  # type: ignore[attr-defined]
        else:
            source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
            callback_type = self._analysis["node_types"][id(node.children[1])]
            callback = self._emit_expression(node.children[1], callback_type)
        if isinstance(callback_type, FunctionType) and callback_type.effects - {"Blocking"}:
            raise self._error("Continuation lowering does not support effectful each callbacks")
        result_type = self._node_semantic_type(node)
        result_llvm = self._llvm_type(result_type)
        element_llvm = self._llvm_type(iterator_type.element)
        callback_function = self._builder.extract_value(callback, 0, name="each_callback_function")
        callback_environment = self._builder.extract_value(callback, 1, name="each_callback_environment")
        output = self._builder.alloca(element_llvm, name="each_output")
        cond_block = self._builder.function.append_basic_block("each_cond")
        body_block = self._builder.function.append_basic_block("each_body")
        success_block = self._builder.function.append_basic_block("each_success")
        error_block = self._builder.function.append_basic_block("each_error")
        merge_block = self._builder.function.append_basic_block("each_merge")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        runtime = self.module.globals.get("sigil_iterator_next") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer())),
            name="sigil_iterator_next",
        )
        status = self._builder.call(runtime, (source, self._void_pointer(output)), name="each_status")
        yielded = self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 1))
        failed = self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 2))
        status_block = self._builder.function.append_basic_block("each_status")
        self._builder.cbranch(yielded, body_block, status_block)
        self._builder.position_at_end(status_block)
        self._builder.cbranch(failed, error_block, success_block)
        self._builder.position_at_end(body_block)
        callback_signature = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), element_llvm))
        callee = self._builder.bitcast(callback_function, callback_signature.as_pointer())
        self._builder.call(callee, (callback_environment, self._builder.load(output)), name="each_callback")
        self._release_managed(self._builder.load(output), iterator_type.element)
        self._builder.branch(cond_block)
        self._builder.position_at_end(success_block)
        success = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 1), 0)
        success = self._builder.insert_value(success, ir.Constant(ir.IntType(8), 0), 1)
        success_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(error_block)
        error_runtime = self.module.globals.get("sigil_pipeline_error") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
            name="sigil_pipeline_error",
        )
        error = self._builder.bitcast(self._builder.call(error_runtime, (source,)), self._llvm_type(result_type.error))
        failure = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 0), 0)
        failure = self._builder.insert_value(failure, error, 2)
        failure_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        result = self._builder.phi(result_llvm, name="each_result")
        result.add_incoming(success, success_end)
        result.add_incoming(failure, failure_end)
        if spread_arguments is None and (
            node.children[1].metadata.get("owned_typeops_result")
            or node.children[1].type
            not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
            }
        ):
            self._release_expression_temporary(callback, callback_type)  # type: ignore[attr-defined]
        if owns_source:
            self._release_expression_temporary(source, iterator_type)  # type: ignore[attr-defined]
        self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
        return result
