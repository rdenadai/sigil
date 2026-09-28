"""Expression lowering mixin."""

from __future__ import annotations


from llvmlite import ir

from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    CHAR,
    FLOAT64,
    INT32,
    INT64,
    CollectionType,
    FLOAT32,
    MapType,
    IteratorType,
    TupleType,
    OptionType,
    ResultType,
    ClassType,
    EntryType,
    FunctionType,
    RangeType,
    STRING,
)
from src.parser.schema import ASTNode, ASTType


class BuiltinsCodegenMixin:
    def _emit_builtin_iter(self, node: ASTNode) -> ir.Value:
        source_type = self._analysis["node_types"].get(id(node.children[0]))
        valid_array = isinstance(source_type, ArrayType)
        valid_tuple = isinstance(source_type, TupleType) and source_type.variadic
        valid_collection = isinstance(source_type, CollectionType) and source_type.name.startswith(("list[", "set["))
        valid_range = isinstance(source_type, RangeType)
        valid_string = source_type == STRING
        valid_map = isinstance(source_type, MapType)
        if (
            not valid_tuple
            and not valid_collection
            and not valid_array
            and not valid_range
            and not valid_string
            and not valid_map
        ):
            raise self._error("iter codegen currently supports only variadic tuples, lists, sets, and ranges")
        element_type = (
            CHAR
            if valid_string
            else EntryType(source_type.key, source_type.value)
            if valid_map
            else source_type.elements[0]
            if valid_tuple
            else source_type.element
        )
        source_node = node.children[0]
        if valid_range and source_node.type == ASTType.RANGE_EXPRESSION:
            range_type = self._range_type
            range_slot = self._builder.alloca(range_type, name="range_iterator_source")
            start_node, stop_node = source_node.children
            start = (
                ir.Constant(ir.IntType(32), self._integer_literal_value(start_node))
                if start_node.type == ASTType.INTEGER_LITERAL
                else self._emit_expression(start_node, source_type.element)
            )
            stop = (
                ir.Constant(ir.IntType(32), self._integer_literal_value(stop_node))
                if stop_node.type == ASTType.INTEGER_LITERAL
                else self._emit_expression(stop_node, source_type.element)
            )
            ascending = self._builder.icmp_signed("<=", start, stop, name="range_ascending")
            step = self._builder.select(
                ascending,
                ir.Constant(ir.IntType(32), 1),
                ir.Constant(ir.IntType(32), -1),
                name="range_iterator_step",
            )
            value = ir.Constant(range_type, None)
            value = self._builder.insert_value(value, start, 0)
            value = self._builder.insert_value(value, stop, 1)
            value = self._builder.insert_value(value, step, 2)
            self._builder.store(value, range_slot)
            source_value = range_slot
        else:
            source_value = self._emit_expression(source_node, source_type)
        if valid_range:
            range_value = self._builder.load(source_value, name="range_value")
            runtime = self.module.globals.get("sigil_range_iterator_new") or ir.Function(
                self.module,
                ir.FunctionType(
                    ir.IntType(8).as_pointer(),
                    (ir.IntType(32), ir.IntType(32), ir.IntType(32), ir.IntType(8)),
                ),
                name="sigil_range_iterator_new",
            )
            return self._builder.call(
                runtime,
                (
                    self._builder.extract_value(range_value, 0),
                    self._builder.extract_value(range_value, 1),
                    self._builder.extract_value(range_value, 2),
                    ir.Constant(ir.IntType(8), int(source_type.inclusive)),
                ),
                name="range_iterator",
            )
        if valid_map:
            key_size = self._type_ops_size(source_type.key)
            value_offset = (
                (key_size + self._type_ops_alignment(source_type.value) - 1)
                // self._type_ops_alignment(source_type.value)
                * self._type_ops_alignment(source_type.value)
            )
            runtime = self.module.globals.get("sigil_map_iterator_new") or ir.Function(
                self.module,
                ir.FunctionType(
                    ir.IntType(8).as_pointer(),
                    (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(64)),
                ),
                name="sigil_map_iterator_new",
            )
            iterator = self._builder.call(
                runtime,
                (
                    source_value,
                    self._void_pointer(self._type_ops_descriptor(element_type)),
                    ir.Constant(ir.IntType(64), 0),
                    ir.Constant(ir.IntType(64), value_offset),
                ),
                name="map_iterator",
            )
            if source_node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                self._release_managed(source_value, source_type)
            return iterator
        tuple_value = source_value
        if valid_tuple:
            runtime_name = "sigil_tuple_iterator_new"
        elif valid_string:
            runtime_name = "sigil_string_iterator_new"
        elif valid_array:
            runtime_name = "sigil_array_iterator_new"
        elif source_type.name.startswith("list["):
            runtime_name = "sigil_list_iterator_new"
        else:
            runtime_name = "sigil_set_iterator_new"
        runtime = self.module.globals.get(runtime_name) or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer())),
            name=runtime_name,
        )
        iterator = self._builder.call(
            runtime,
            (tuple_value, self._void_pointer(self._type_ops_descriptor(element_type))),
            name="tuple_iterator",
        )
        if node.children[0].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._release_managed(tuple_value, source_type)
        return iterator

    def _emit_builtin_next(self, node: ASTNode) -> ir.Value:
        iterator_type = self._analysis["node_types"].get(id(node.children[0]))
        if not isinstance(iterator_type, IteratorType):
            raise self._error("next codegen requires Iterator")
        element_type = iterator_type.element
        llvm_element = self._llvm_type(element_type)
        iterator = self._emit_expression(node.children[0], iterator_type)
        output = self._builder.alloca(llvm_element, name="iterator_output")
        runtime = self.module.globals.get("sigil_iterator_next") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer())),
            name="sigil_iterator_next",
        )
        status = self._builder.call(
            runtime, (iterator, self._builder.bitcast(output, ir.IntType(8).as_pointer())), name="iterator_status"
        )
        result_type = ResultType(OptionType(element_type), ClassType("PipelineError"))
        result_llvm = self._llvm_type(result_type)
        option_llvm = self._llvm_type(result_type.success)
        value_block = self._builder.function.append_basic_block("iterator_value")
        empty_block = self._builder.function.append_basic_block("iterator_empty")
        error_block = self._builder.function.append_basic_block("iterator_error")
        merge_block = self._builder.function.append_basic_block("iterator_merge")
        switch = self._builder.switch(status, empty_block)
        switch.add_case(ir.Constant(ir.IntType(8), 1), value_block)
        switch.add_case(ir.Constant(ir.IntType(8), 2), error_block)
        self._builder.position_at_end(value_block)
        present = ir.Constant(option_llvm, None)
        present = self._builder.insert_value(present, ir.Constant(ir.IntType(1), 1), 0)
        present = self._builder.insert_value(present, self._builder.load(output), 1)
        ok = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 1), 0)
        ok = self._builder.insert_value(ok, present, 1)
        value_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(empty_block)
        empty = self._builder.insert_value(ir.Constant(option_llvm, None), ir.Constant(ir.IntType(1), 0), 0)
        empty_result = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 1), 0)
        empty_result = self._builder.insert_value(empty_result, empty, 1)
        empty_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(error_block)
        error_runtime = self.module.globals.get("sigil_pipeline_error") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
            name="sigil_pipeline_error",
        )
        error_payload = self._builder.call(error_runtime, (iterator,), name="iterator_error")
        error_payload = self._builder.bitcast(error_payload, self._llvm_type(result_type.error))
        error_result = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 0), 0)
        error_result = self._builder.insert_value(error_result, error_payload, 2)
        error_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        result = self._builder.phi(result_llvm, name="next_result")
        result.add_incoming(ok, value_end)
        result.add_incoming(empty_result, empty_end)
        result.add_incoming(error_result, error_end)
        if node.children[0].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._release_managed(iterator, iterator_type)
        return result

    def _emit_builtin_adapter(self, node: ASTNode, *, skip: bool) -> ir.Value:
        source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
        count = self._emit_expression(node.children[1], INT32)
        if count.type != ir.IntType(64):
            count = self._builder.sext(count, ir.IntType(64), name="adapter_count")
        runtime_name = "sigil_skip_iterator_new" if skip else "sigil_take_iterator_new"
        runtime = self.module.globals.get(runtime_name) or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64))
            ),
            name=runtime_name,
        )
        result = self._builder.call(
            runtime,
            (source, self._void_pointer(self._type_ops_descriptor(iterator_type.element)), count),
            name=runtime_name.removeprefix("sigil_"),
        )
        if owns_source:
            self._release_managed(source, iterator_type)
        return result

    def _emit_callback_adapter(self, node: ASTNode, *, filter_values: bool) -> ir.Value:
        source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
        callback_type = self._analysis["node_types"].get(id(node.children[1]))
        if not isinstance(iterator_type, IteratorType) or not isinstance(callback_type, FunctionType):
            raise self._error("pipeline callback requires Iterator and Callable")
        callback = self._emit_expression(node.children[1], callback_type)
        callback_function = self._builder.extract_value(callback, 0, name="pipeline_callback_function")
        callback_environment = self._builder.extract_value(callback, 1, name="pipeline_callback_environment")
        input_type = self._llvm_type(iterator_type.element)
        output_type = input_type if filter_values else self._llvm_type(callback_type.returns)
        trampoline_type = ir.FunctionType(
            ir.IntType(8),
            (
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
            ),
        )
        trampoline = ir.Function(self.module, trampoline_type, name=f"pipeline_callback.{len(self.module.functions)}")
        trampoline.linkage = "internal"
        builder = ir.IRBuilder(trampoline.append_basic_block("entry"))
        typed_function = ir.FunctionType(
            output_type if not filter_values else ir.IntType(1), (ir.IntType(8).as_pointer(), input_type)
        )
        callee = builder.bitcast(trampoline.args[0], typed_function.as_pointer())
        input_pointer = builder.bitcast(trampoline.args[2], input_type.as_pointer())
        result = builder.call(callee, (trampoline.args[1], builder.load(input_pointer)))
        if filter_values:
            builder.ret(builder.zext(result, ir.IntType(8)))
        else:
            output_pointer = builder.bitcast(trampoline.args[3], output_type.as_pointer())
            builder.store(result, output_pointer)
            builder.ret(ir.Constant(ir.IntType(8), 1))
        runtime_name = "sigil_filter_iterator_new" if filter_values else "sigil_transform_iterator_new"
        runtime_type = (
            ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                ),
            )
            if not filter_values
            else ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                    ir.IntType(8).as_pointer(),
                ),
            )
        )
        runtime = self.module.globals.get(runtime_name) or ir.Function(self.module, runtime_type, name=runtime_name)
        source_ops = self._void_pointer(self._type_ops_descriptor(iterator_type.element))
        callback_pointer = self._builder.bitcast(callback_function, ir.IntType(8).as_pointer())
        if filter_values:
            result = self._builder.call(
                runtime,
                (
                    source,
                    source_ops,
                    self._builder.bitcast(trampoline, ir.IntType(8).as_pointer()),
                    callback_pointer,
                    callback_environment,
                ),
                name="filter_iterator",
            )
        else:
            result = self._builder.call(
                runtime,
                (
                    source,
                    source_ops,
                    self._void_pointer(self._type_ops_descriptor(callback_type.returns)),
                    self._builder.bitcast(trampoline, ir.IntType(8).as_pointer()),
                    callback_pointer,
                    callback_environment,
                ),
                name="transform_iterator",
            )
        if node.children[1].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._release_managed(callback, callback_type)
        if owns_source:
            self._release_managed(source, iterator_type)
        return result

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
        output = self._builder.alloca(element_llvm, name="to_list_output")
        cond_block = self._builder.function.append_basic_block("to_list_cond")
        body_block = self._builder.function.append_basic_block("to_list_body")
        success_block = self._builder.function.append_basic_block("to_list_success")
        error_block = self._builder.function.append_basic_block("to_list_error")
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
        self._builder.cbranch(append_ok, cond_block, error_block)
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
            self._release_managed(source, iterator_type)
        return result

    def _emit_builtin_reduce(self, node: ASTNode) -> ir.Value:
        source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
        accumulator_type = self._analysis["node_types"][id(node.children[1])]
        callback_type = self._analysis["node_types"][id(node.children[2])]
        result_type = self._node_semantic_type(node)
        result_llvm = self._llvm_type(result_type)
        accumulator_llvm = self._llvm_type(accumulator_type)
        element_llvm = self._llvm_type(iterator_type.element)
        accumulator = self._builder.alloca(accumulator_llvm, name="reduce_accumulator")
        seed = self._emit_expression(node.children[1], accumulator_type)
        self._builder.store(seed, accumulator)
        callback = self._emit_expression(node.children[2], callback_type)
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
        self._release_managed(self._builder.load(accumulator), accumulator_type)
        self._builder.store(next_value, accumulator)
        self._builder.branch(cond_block)
        self._builder.position_at_end(success_block)
        success = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 1), 0)
        success = self._builder.insert_value(success, self._builder.load(accumulator), 1)
        success_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(error_block)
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
        if node.children[2].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._release_managed(callback, callback_type)
        if owns_source:
            self._release_managed(source, iterator_type)
        return result

    def _emit_builtin_each(self, node: ASTNode) -> ir.Value:
        source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
        callback_type = self._analysis["node_types"][id(node.children[1])]
        result_type = self._node_semantic_type(node)
        result_llvm = self._llvm_type(result_type)
        element_llvm = self._llvm_type(iterator_type.element)
        callback = self._emit_expression(node.children[1], callback_type)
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
        if node.children[1].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._release_managed(callback, callback_type)
        if owns_source:
            self._release_managed(source, iterator_type)
        return result

    def _emit_adapter_source(self, source_node: ASTNode) -> tuple[ir.Value, IteratorType, bool]:
        source_type = self._analysis["node_types"].get(id(source_node))
        if isinstance(source_type, IteratorType):
            return self._emit_expression(source_node, source_type), source_type, False
        if isinstance(source_type, TupleType):
            element_type = source_type.elements[0]
        elif isinstance(source_type, ArrayType):
            element_type = source_type.element
        elif isinstance(source_type, CollectionType) or isinstance(source_type, RangeType):
            element_type = source_type.element
        elif isinstance(source_type, MapType):
            element_type = EntryType(source_type.key, source_type.value)
        elif source_type == STRING:
            element_type = CHAR
        else:
            raise self._error("pipeline adapter requires an iterable source")
        iterator_type = IteratorType(element_type)
        synthetic = ASTNode(type=ASTType.CALL_EXPRESSION, value="iter", children=[source_node], token=source_node.token)
        return self._emit_builtin_iter(synthetic), iterator_type, True

    def _print_runtime(self, suffix: str, param_type: ir.Type) -> ir.Function:
        name = f"sigil_print_{suffix}"
        function = self.module.globals.get(name)
        if function is None:
            function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), [param_type]), name=name)
        return function

    def _emit_builtin_range(self, node) -> ir.Value:
        """Lower range(stop), range(start, stop), or range(start, stop, step).

        Produces an opaque sigil.range struct {i32, i32, i32} on the stack
        and returns a pointer to it. The struct is consumed by the for-loop
        emitter in src/codegen/statements.py, which extracts the fields and
        branches on the sign of step to drive ascending or descending
        iteration.
        """
        int32 = ir.IntType(32)
        range_type = self._range_type
        zero = ir.Constant(int32, 0)
        one = ir.Constant(int32, 1)
        if len(node.children) == 1:
            start = zero
            stop = self._emit_expression(node.children[0], INT32)
            step = one
        elif len(node.children) == 2:
            start = self._emit_expression(node.children[0], INT32)
            stop = self._emit_expression(node.children[1], INT32)
            step = one
        else:
            start = self._emit_expression(node.children[0], INT32)
            stop = self._emit_expression(node.children[1], INT32)
            step = self._emit_expression(node.children[2], INT32)
        slot = self._builder.alloca(range_type, name="range")
        undef = ir.Constant(range_type, None)
        with_start = self._builder.insert_value(undef, start, 0, name="range_start")
        with_both = self._builder.insert_value(with_start, stop, 1, name="range_stop")
        final = self._builder.insert_value(with_both, step, 2, name="range_step")
        self._builder.store(final, slot)
        return slot

    def _emit_builtin_print(self, node: ASTNode) -> ir.Value:
        if not node.children:
            raise self._error("print requires exactly one argument")
        semantic_type = self._analysis["node_types"].get(id(node.children[0]))
        primitive_prints = {
            BYTE: "byte",
            CHAR: "char",
            INT32: "i32",
            INT64: "i64",
            FLOAT32: "f32",
            FLOAT64: "f64",
            BOOL: "bool",
            STRING: "string",
        }
        if (
            isinstance(semantic_type, CollectionType)
            and semantic_type.name.startswith("list[")
            and semantic_type.element in primitive_prints
        ):
            suffix = primitive_prints[semantic_type.element]
            value = self._emit_expression(node.children[0], semantic_type)
            runtime = self.module.globals.get(f"sigil_print_{suffix}_list") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                name=f"sigil_print_{suffix}_list",
            )
            result = self._builder.call(runtime, (value,), name="print_list")
            if node.children[0].type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(value, semantic_type)
            return result
        if (
            isinstance(semantic_type, CollectionType)
            and semantic_type.name.startswith("set[")
            and semantic_type.element in {INT32, INT64, FLOAT64, BOOL, STRING}
        ):
            suffix = {
                INT32: "i32",
                INT64: "i64",
                FLOAT64: "f64",
                BOOL: "bool",
                STRING: "string",
            }[semantic_type.element]
            value = self._emit_expression(node.children[0], semantic_type)
            runtime = self.module.globals.get(f"sigil_print_{suffix}_set") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                name=f"sigil_print_{suffix}_set",
            )
            result = self._builder.call(runtime, (value,), name="print_set")
            if node.children[0].type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(value, semantic_type)
            return result
        if isinstance(semantic_type, MapType) and semantic_type.key == STRING and semantic_type.value == INT32:
            value = self._emit_expression(node.children[0], semantic_type)
            runtime = self.module.globals.get("sigil_print_string_i32_map") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                name="sigil_print_string_i32_map",
            )
            result = self._builder.call(runtime, (value,), name="print_map")
            if node.children[0].type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(value, semantic_type)
            return result
        if isinstance(semantic_type, MapType) and semantic_type.key == INT32 and semantic_type.value == STRING:
            value = self._emit_expression(node.children[0], semantic_type)
            runtime = self.module.globals.get("sigil_print_i32_string_map") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                name="sigil_print_i32_string_map",
            )
            result = self._builder.call(runtime, (value,), name="print_map")
            if node.children[0].type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(value, semantic_type)
            return result
        if (
            isinstance(semantic_type, MapType)
            and semantic_type.key == semantic_type.value
            and semantic_type.key in {INT32, INT64, FLOAT64, BOOL}
        ):
            suffix = {INT32: "i32", INT64: "i64", FLOAT64: "f64", BOOL: "bool"}[semantic_type.key]
            value = self._emit_expression(node.children[0], semantic_type)
            runtime = self.module.globals.get(f"sigil_print_{suffix}_map") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                name=f"sigil_print_{suffix}_map",
            )
            result = self._builder.call(runtime, (value,), name="print_map")
            if node.children[0].type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(value, semantic_type)
            return result
        if isinstance(semantic_type, ArrayType) and semantic_type.element in primitive_prints:
            suffix = primitive_prints[semantic_type.element]
            value = self._emit_expression(node.children[0], semantic_type)
            runtime = self.module.globals.get(f"sigil_print_{suffix}_array") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                name=f"sigil_print_{suffix}_array",
            )
            result = self._builder.call(runtime, (value,), name="print_array")
            if node.children[0].type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(value, semantic_type)
            return result
        if (
            isinstance(semantic_type, TupleType)
            and semantic_type.elements
            and all(
                element == semantic_type.elements[0] and element in primitive_prints
                for element in semantic_type.elements
            )
        ):
            suffix = primitive_prints[semantic_type.elements[0]]
            value = self._emit_expression(node.children[0], semantic_type)
            slot = self._builder.alloca(value.type, name="print_tuple")
            self._builder.store(value, slot)
            runtime = self.module.globals.get(f"sigil_print_{suffix}_values") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), ir.IntType(64))),
                name=f"sigil_print_{suffix}_values",
            )
            result = self._builder.call(
                runtime,
                (
                    self._builder.bitcast(slot, ir.IntType(8).as_pointer()),
                    ir.Constant(ir.IntType(64), len(semantic_type.elements)),
                ),
                name="print_tuple",
            )
            self._release_call_temporaries([])
            return result
        value = self._emit_expression(node.children[0])
        llvm_type = value.type
        if isinstance(llvm_type, ir.IntType):
            width = llvm_type.width
            if width == 1:
                runtime = self._print_runtime("bool", ir.IntType(32))
                value = self._builder.zext(value, ir.IntType(32), name="print_bool")
            elif width == 8:
                runtime = self._print_runtime("i32", ir.IntType(32))
                source_type = self._analysis["node_types"].get(id(node.children[0]))
                extension = "zext" if source_type == BYTE else "sext"
                value = getattr(self._builder, extension)(value, ir.IntType(32), name="print_byte")
            elif width == 32:
                source_type = self._analysis["node_types"].get(id(node.children[0]))
                runtime = self._print_runtime("char" if source_type == CHAR else "i32", llvm_type)
            elif width == 64:
                runtime = self._print_runtime("i64", llvm_type)
            else:
                raise self._error(f"print does not support integer width {width}")
        elif isinstance(llvm_type, ir.FloatType):
            runtime = self._print_runtime("f32", llvm_type)
        elif isinstance(llvm_type, ir.DoubleType):
            runtime = self._print_runtime("f64", llvm_type)
        elif isinstance(llvm_type, ir.PointerType) and llvm_type.pointee == ir.IntType(8):
            runtime = self._print_runtime("string", llvm_type)
        elif self._is_complex_value(value):
            function_type = ir.FunctionType(ir.VoidType(), [ir.DoubleType(), ir.DoubleType()])
            runtime = self.module.globals.get("sigil_print_complex") or ir.Function(
                self.module, function_type, name="sigil_print_complex"
            )
            loaded = self._builder.load(value, name="print_complex")
            real = self._builder.extract_value(loaded, 0, name="print_complex_real")
            imag = self._builder.extract_value(loaded, 1, name="print_complex_imag")
            result = self._builder.call(runtime, (real, imag), name="print_complex_call")
            self._release_call_temporaries([])
            return result
        else:
            raise self._error(f"print does not support argument type {llvm_type}")
        result = self._builder.call(runtime, (value,), name="print_call")
        self._release_call_temporaries([])
        return result

    def _emit_builtin_len(self, node: ASTNode, llvm_type: ir.Type) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("len requires exactly one argument")
        semantic_type = self._analysis["node_types"].get(id(node.children[0]))
        if isinstance(semantic_type, ArrayType):
            return ir.Constant(ir.IntType(32), semantic_type.length)
        value = self._emit_expression(node.children[0])
        int64 = ir.IntType(64)
        int32 = ir.IntType(32)
        collection_type = self._analysis["node_types"].get(id(node.children[0]))
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_scalar_length") or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name="sigil_string_scalar_length"
            )
            raw_length = self._builder.call(runtime, (value,), name="string_scalar_length")
            return self._builder.trunc(raw_length, int32, name="string_length")
        if isinstance(collection_type, CollectionType):
            kind = "set" if collection_type.name.startswith("set[") else "list"
            runtime_name = f"sigil_{kind}_len"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name=runtime_name
            )
            raw_length = self._builder.call(runtime, (value,), name="collection_length_raw")
            return self._builder.trunc(raw_length, int32, name="collection_length")
        if isinstance(collection_type, MapType):
            runtime = self.module.globals.get("sigil_map_len") or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name="sigil_map_len"
            )
            raw_length = self._builder.call(runtime, (value,), name="collection_length_raw")
            return self._builder.trunc(raw_length, int32, name="collection_length")
        raise self._error(f"len does not support argument type {value.type}")

    def _emit_builtin_abs(self, node: ASTNode) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("abs requires exactly one argument")
        value = self._emit_expression(node.children[0])
        llvm_type = value.type
        if isinstance(llvm_type, ir.IntType):
            width = llvm_type.width
            if width not in {8, 32, 64}:
                raise self._error(f"abs does not support integer width {width}")
            minimum = ir.Constant(llvm_type, -(2 ** (width - 1)))
            is_minimum = self._builder.icmp_signed("==", value, minimum, name="abs_int_minimum")
            trap_block = self._builder.function.append_basic_block("trap_abs_minimum")
            continue_block = self._builder.function.append_basic_block("after_abs_minimum")
            self._builder.cbranch(is_minimum, trap_block, continue_block)
            trap_builder = ir.IRBuilder(trap_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            trap_builder.call(trap, ())
            trap_builder.unreachable()
            self._builder.position_at_end(continue_block)
            intrinsic_name = f"llvm.abs.i{width}"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module,
                ir.FunctionType(llvm_type, [llvm_type, ir.IntType(1)]),
                name=intrinsic_name,
            )
            return self._builder.call(intrinsic, (value, ir.Constant(ir.IntType(1), 0)), name="abs")
        if isinstance(llvm_type, ir.FloatType):
            intrinsic_name = "llvm.fabs.f32"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (value,), name="abs")
        if isinstance(llvm_type, ir.DoubleType):
            intrinsic_name = "llvm.fabs.f64"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (value,), name="abs")
        raise self._error(f"abs does not support argument type {llvm_type}")

    def _emit_builtin_minmax(self, node: ASTNode, *, take_min: bool) -> ir.Value:
        if len(node.children) != 2:
            raise self._error("min/max require exactly two arguments")
        left = self._emit_expression(node.children[0])
        right = self._emit_expression(node.children[1])
        if left.type != right.type:
            raise self._error("min/max arguments must share a type")
        llvm_type = left.type
        predicate = "<" if take_min else ">"
        if isinstance(llvm_type, ir.IntType):
            cmp = self._builder.icmp_signed(predicate, left, right, name="cmp")
            return self._builder.select(cmp, left, right, name="minmax")
        if isinstance(llvm_type, ir.FloatType):
            intrinsic_name = ("llvm.minnum" if take_min else "llvm.maxnum") + ".f32"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type, llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (left, right), name="minmax")
        if isinstance(llvm_type, ir.DoubleType):
            intrinsic_name = ("llvm.minnum" if take_min else "llvm.maxnum") + ".f64"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type, llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (left, right), name="minmax")
        raise self._error(f"min/max do not support argument type {llvm_type}")
