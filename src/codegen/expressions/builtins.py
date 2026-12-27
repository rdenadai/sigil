"""Expression lowering mixin."""

from __future__ import annotations

from typing import Any

from llvmlite import ir

from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    SemanticType,
    CHAR,
    COMPLEX,
    INT32,
    INT64,
    INT8,
    CollectionType,
    MapType,
    MatrixType,
    IteratorType,
    TupleType,
    OptionType,
    ResultType,
    EntryType,
    FunctionType,
    RangeType,
    STRING,
    builtin_print_suffix,
    is_printable,
)
from src.analyzer.core_protocols import PIPELINE_ERROR
from src.analyzer.iterables import iterated_element
from src.parser.schema import ASTNode, ASTType
from src.codegen.element_access import length_function
from src.codegen.expressions.numeric import NumericBuiltinsCodegenMixin
from src.codegen.expressions.pipelines import PipelineTerminalsCodegenMixin
from src.codegen.expressions.printing import CollectionPrintingCodegenMixin
from src.codegen.expressions.text import TextCodegenMixin


class BuiltinsCodegenMixin(
    TextCodegenMixin, CollectionPrintingCodegenMixin, NumericBuiltinsCodegenMixin, PipelineTerminalsCodegenMixin
):
    def _emit_builtin_iter(self, node: ASTNode) -> ir.Value:
        """Lower `iter(source)` of a built-in type."""
        source_type = self._analysis["node_types"].get(id(node.children[0]))
        valid_range = isinstance(source_type, RangeType)
        source_node = node.children[0]
        if valid_range and source_node.type == ASTType.RANGE_EXPRESSION:
            wide_range = source_type.element == INT64
            range_type = self._range64_type if wide_range else self._range_type
            integer_type = ir.IntType(64 if wide_range else 32)
            range_slot = self._builder.alloca(range_type, name="range_iterator_source")
            start_node, stop_node = source_node.children
            start = (
                ir.Constant(integer_type, self._integer_literal_value(start_node))
                if start_node.type == ASTType.INTEGER_LITERAL
                else self._emit_expression(start_node, source_type.element)
            )
            stop = (
                ir.Constant(integer_type, self._integer_literal_value(stop_node))
                if stop_node.type == ASTType.INTEGER_LITERAL
                else self._emit_expression(stop_node, source_type.element)
            )
            if source_type.element in {BYTE, INT8}:
                extension = self._builder.zext if source_type.element == BYTE else self._builder.sext
                if start.type != integer_type:
                    start = extension(start, integer_type)
                if stop.type != integer_type:
                    stop = extension(stop, integer_type)
            ascending = self._builder.icmp_signed("<=", start, stop, name="range_ascending")
            step = self._builder.select(
                ascending,
                ir.Constant(integer_type, 1),
                ir.Constant(integer_type, -1),
                name="range_iterator_step",
            )
            value = ir.Constant(range_type, None)
            value = self._builder.insert_value(value, start, 0)
            value = self._builder.insert_value(value, stop, 1)
            value = self._builder.insert_value(value, step, 2)
            value = self._builder.insert_value(value, ir.Constant(ir.IntType(8), int(source_type.inclusive)), 3)
            self._builder.store(value, range_slot)
            source_value = range_slot
        else:
            source_value = self._emit_expression(source_node, source_type)
        iterator = self._new_iterator(source_type, source_value)
        borrowed = self._operand_is_borrowed if valid_range else self._junction_expression_is_borrowed  # type: ignore[attr-defined]
        if source_node.type != ASTType.RANGE_EXPRESSION and not borrowed(source_node):
            self._release_expression_temporary(source_value, source_type)  # type: ignore[attr-defined]
        return iterator

    def _new_iterator(self, source_type: SemanticType, source_value: ir.Value) -> ir.Value:
        """Create an iterator over a value of a built-in type, which it keeps alive."""
        if isinstance(source_type, RangeType):
            range_value = self._builder.load(source_value, name="range_value")
            wide_range = source_type.element == INT64
            runtime_name = (
                "sigil_range_iterator_new_i64"
                if wide_range
                else "sigil_range_iterator_new_byte"
                if source_type.element == BYTE
                else "sigil_range_iterator_new_i8"
                if source_type.element == INT8
                else "sigil_range_iterator_new"
            )
            integer_type = ir.IntType(64 if wide_range else 32)
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module,
                ir.FunctionType(
                    ir.IntType(8).as_pointer(),
                    (integer_type, integer_type, integer_type, ir.IntType(8)),
                ),
                name=runtime_name,
            )
            return self._builder.call(
                runtime,
                (
                    self._builder.extract_value(range_value, 0),
                    self._builder.extract_value(range_value, 1),
                    self._builder.extract_value(range_value, 2),
                    self._builder.extract_value(range_value, 3),
                ),
                name="range_iterator",
            )
        element_type = iterated_element(source_type)
        if isinstance(source_type, MapType):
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
            return self._builder.call(
                runtime,
                (
                    source_value,
                    self._void_pointer(self._type_ops_descriptor(element_type)),
                    ir.Constant(ir.IntType(64), 0),
                    ir.Constant(ir.IntType(64), value_offset),
                ),
                name="map_iterator",
            )
        if isinstance(source_type, TupleType):
            runtime_name = "sigil_tuple_iterator_new"
        elif source_type == STRING:
            runtime_name = "sigil_string_iterator_new"
        elif isinstance(source_type, ArrayType):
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
        return self._builder.call(
            runtime,
            (source_value, self._void_pointer(self._type_ops_descriptor(element_type))),
            name="tuple_iterator",
        )

    def _emit_provided_iterator(self, method: str, value: ir.Value, kind: SemanticType) -> ir.Value:
        """Lower `x.iter()` and `x.reversed()` of a built-in type. The iterator belongs to the caller."""
        if isinstance(kind, IteratorType):
            self._retain_managed(value, kind)  # type: ignore[attr-defined]
            return value
        iterator = self._new_iterator(kind, value)
        if method == "reversed":
            pointer = ir.IntType(8).as_pointer()
            runtime = self.module.globals.get("sigil_iterator_reverse") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_iterator_reverse"
            )
            self._builder.call(runtime, (iterator,))
        return iterator

    def _emit_builtin_next(self, node: ASTNode) -> ir.Value:
        iterator_type = self._analysis["node_types"].get(id(node.children[0]))
        if not isinstance(iterator_type, IteratorType):
            raise self._error("next codegen requires Iterator")
        element_type = iterator_type.element
        llvm_element = self._result_payload_llvm_type(element_type)  # type: ignore[attr-defined]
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
        result_type = ResultType(OptionType(element_type), PIPELINE_ERROR)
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
        error_payload = self._emit_pipeline_error(iterator)  # type: ignore[attr-defined]
        error_result = self._builder.insert_value(ir.Constant(result_llvm, None), ir.Constant(ir.IntType(8), 0), 0)
        error_result = self._builder.insert_value(error_result, error_payload, 2)
        error_end = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        result = self._builder.phi(result_llvm, name="next_result")
        result.add_incoming(ok, value_end)
        result.add_incoming(empty_result, empty_end)
        result.add_incoming(error_result, error_end)
        if not self._junction_expression_is_borrowed(node.children[0]):
            self._release_expression_temporary(iterator, iterator_type)  # type: ignore[attr-defined]
        return result

    def _emit_spread_adapter_arguments(self: Any, node: ASTNode):
        spread_arguments = node.metadata["builtin_spread_arguments"]
        temporaries = []
        trailing = []
        position = 0
        for argument in node.children:
            length = len(argument.metadata["spread_items"]) if argument.type == ASTType.SPREAD_EXPRESSION else 1
            group = spread_arguments[position : position + length]
            values, owned = self._emit_call_arguments(  # type: ignore[attr-defined]
                [argument],
                group,
                argument_types=tuple(self._node_semantic_type(item) for item in group),
                source_indices=list(range(length)),
            )
            temporaries.extend(owned)
            for value in values:
                if position == 0:
                    source_node = ASTNode(type=ASTType.IDENTIFIER, value="$spread_adapter_source", token=node.token)
                    self._analysis["node_types"][self._keep_synthetic_node(source_node)] = self._node_semantic_type(
                        spread_arguments[0]
                    )
                    previous_defaults = self._default_values
                    self._default_values = {**previous_defaults, str(source_node.value): value}
                    try:
                        source, iterator_type, owns_source = self._emit_adapter_source(source_node)
                    finally:
                        self._default_values = previous_defaults
                        self._analysis["node_types"].pop(id(source_node), None)
                    if not owns_source and not any(tracked is source for tracked, _ in owned):
                        source = self._acquire_value(source, iterator_type)
                        owns_source = True
                    if owns_source and not any(
                        tracked is source for tracked, _ in getattr(self, "_expression_temporaries", ())
                    ):
                        self._track_expression_temporary(source, iterator_type)
                else:
                    if not any(tracked is value for tracked, _ in owned):
                        value_type = self._node_semantic_type(spread_arguments[position])
                        value = self._acquire_value(value, value_type)
                        temporary = (value, value_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)
                    trailing.append(value)
                position += 1
        return source, iterator_type, owns_source, trailing, temporaries

    def _emit_builtin_adapter(self, node: ASTNode, *, skip: bool) -> ir.Value:
        temporaries = []
        if node.metadata.get("builtin_spread_arguments") is not None:
            source, iterator_type, owns_source, trailing, temporaries = self._emit_spread_adapter_arguments(node)
            count = trailing[0]
        else:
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
            self._release_expression_temporary(source, iterator_type)  # type: ignore[attr-defined]
        self._release_call_temporaries(temporaries)
        return result

    def _emit_callback_adapter(self, node: ASTNode, *, filter_values: bool) -> ir.Value:
        spread_arguments = node.metadata.get("builtin_spread_arguments")
        temporaries = []
        if spread_arguments is not None:
            source, iterator_type, owns_source, trailing, temporaries = self._emit_spread_adapter_arguments(node)
            callback = trailing[0]
            callback_type = self._node_semantic_type(spread_arguments[1])  # type: ignore[attr-defined]
        else:
            source, iterator_type, owns_source = self._emit_adapter_source(node.children[0])
            callback_type = self._analysis["node_types"].get(id(node.children[1]))
        if not isinstance(iterator_type, IteratorType) or not isinstance(callback_type, FunctionType):
            raise self._error("pipeline callback requires Iterator and Callable")
        if spread_arguments is None:
            callback = self._emit_expression(node.children[1], callback_type)
        trampoline, callback_pointer, callback_environment = self._emit_callback_parts(
            callback, iterator_type.element, callback_type, filter_values=filter_values
        )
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
        if filter_values:
            result = self._builder.call(
                runtime,
                (
                    source,
                    source_ops,
                    trampoline,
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
                    trampoline,
                    callback_pointer,
                    callback_environment,
                ),
                name="transform_iterator",
            )
        if spread_arguments is None and not self._junction_expression_is_borrowed(node.children[1]):
            self._release_expression_temporary(callback, callback_type)  # type: ignore[attr-defined]
        if owns_source:
            self._release_expression_temporary(source, iterator_type)  # type: ignore[attr-defined]
        self._release_call_temporaries(temporaries)
        return result

    def _emit_callback_parts(
        self, callback: ir.Value, element: SemanticType, callback_type: FunctionType, *, filter_values: bool = False
    ) -> tuple[ir.Value, ir.Value, ir.Value]:
        """Return what the runtime needs to call a function value for an element: a trampoline, its code, its state."""
        callback_function = self._builder.extract_value(callback, 0, name="pipeline_callback_function")
        callback_environment = self._builder.extract_value(callback, 1, name="pipeline_callback_environment")
        input_type = self._result_payload_llvm_type(element)  # type: ignore[attr-defined]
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
        function_pointer = self._builder.bitcast(callback_function, ir.IntType(8).as_pointer())
        return self._builder.bitcast(trampoline, ir.IntType(8).as_pointer()), function_pointer, callback_environment

    def _emit_adapter_source(self, source_node: ASTNode) -> tuple[ir.Value, IteratorType, bool]:
        source_type = self._analysis["node_types"].get(id(source_node))
        if isinstance(source_type, IteratorType):
            owns_source = not self._operand_is_borrowed(source_node)  # type: ignore[attr-defined]
            return self._emit_expression(source_node, source_type), source_type, owns_source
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
        """Lower range(stop), range(start, stop), or range(start, stop, step)."""
        return self._emit_range_value(*self._emit_range_arguments(node), ir.Constant(ir.IntType(8), 0))

    def _emit_range_arguments(self, node) -> tuple[ir.Value, ir.Value, ir.Value]:
        """Emit the start, the stop and the step of a call of `range`."""
        element = self._node_semantic_type(node).element  # type: ignore[attr-defined]
        bound = ir.IntType(64 if element == INT64 else 32)
        zero = ir.Constant(bound, 0)
        one = ir.Constant(bound, 1)
        spread_arguments = node.metadata.get("builtin_spread_arguments")
        if spread_arguments is not None:
            values, temporaries = self._emit_call_arguments(  # type: ignore[attr-defined]
                node.children,
                spread_arguments,
                argument_types=tuple(element for _ in spread_arguments),
                source_indices=list(range(len(spread_arguments))),
            )
            self._release_call_temporaries(temporaries)
            start, stop, step = (
                (zero, values[0], one)
                if len(values) == 1
                else (values[0], values[1], one if len(values) == 2 else values[2])
            )
        elif len(node.children) == 1:
            start = zero
            stop = self._emit_expression(node.children[0], element)
            step = one
        elif len(node.children) == 2:
            start = self._emit_expression(node.children[0], element)
            stop = self._emit_expression(node.children[1], element)
            step = one
        else:
            start = self._emit_expression(node.children[0], element)
            stop = self._emit_expression(node.children[1], element)
            step = self._emit_expression(node.children[2], element)
        return start, stop, step

    def _check_range_step(self, step: ir.Value) -> None:
        if not isinstance(step, ir.Constant) or step.constant == 0:
            self._trap_if(self._builder.icmp_signed("==", step, ir.Constant(step.type, 0)), "zero_step")  # type: ignore[attr-defined]

    def _emit_range_value(self, start: ir.Value, stop: ir.Value, step: ir.Value, inclusive: ir.Value) -> ir.Value:
        self._check_range_step(step)
        pointer = ir.IntType(8).as_pointer()
        wide_range = start.type == ir.IntType(64)
        runtime_name = "sigil_range_new_i64" if wide_range else "sigil_range_new"
        runtime = self.module.globals.get(runtime_name) or ir.Function(
            self.module,
            ir.FunctionType(pointer, (start.type, start.type, start.type, ir.IntType(8))),
            name=runtime_name,
        )
        return self._builder.bitcast(
            self._builder.call(runtime, (start, stop, step, inclusive), name="range"),
            (self._range64_type if wide_range else self._range_type).as_pointer(),
        )

    def _emit_builtin_print(self, node: ASTNode) -> ir.Value:
        if not node.children:
            raise self._error("print requires exactly one argument")
        argument = node.children[0]
        semantic_type = self._substitute_type(self._node_semantic_type(argument), self._type_substitutions)  # type: ignore[attr-defined]
        if not is_printable(semantic_type):
            return self._emit_text_print(argument, semantic_type)  # type: ignore[attr-defined]
        if isinstance(semantic_type, (ArrayType, CollectionType, MapType, MatrixType, TupleType)):
            if self._worker_program:  # type: ignore[attr-defined]
                # One write for the whole text: the output of another worker must not come between its parts.
                return self._emit_text_print(argument, semantic_type)  # type: ignore[attr-defined]
            return self._emit_collection_print(argument, semantic_type)
        suffix = builtin_print_suffix(semantic_type)
        if suffix is None:
            raise self._error(f"print does not support argument type '{semantic_type}'")
        if semantic_type == COMPLEX:
            value = self._emit_expression(argument)
            function_type = ir.FunctionType(ir.VoidType(), [ir.DoubleType(), ir.DoubleType()])
            runtime = self.module.globals.get("sigil_print_complex") or ir.Function(
                self.module, function_type, name="sigil_print_complex"
            )
            loaded = self._builder.load(value, name="print_complex")
            real = self._builder.extract_value(loaded, 0, name="print_complex_real")
            imag = self._builder.extract_value(loaded, 1, name="print_complex_imag")
            result = self._builder.call(runtime, (real, imag), name="print_complex_call")
            if argument.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(value, semantic_type)
            self._release_call_temporaries([])
            return result

        value = self._emit_expression(argument)
        if semantic_type in {BOOL, BYTE}:
            value = self._builder.zext(value, ir.IntType(32))
        elif semantic_type == INT8:
            value = self._builder.sext(value, ir.IntType(32))
        runtime = self._print_runtime(suffix, value.type)
        result = self._builder.call(runtime, (value,), name="print_call")
        if semantic_type == STRING and (
            argument.metadata.get("owned_typeops_result") or not self._effect_value_is_borrowed(argument)
        ):
            self._release_expression_temporary(value, STRING)  # type: ignore[attr-defined]
        if (
            argument.type == ASTType.ASSIGNMENT_EXPRESSION
            and argument.metadata.get("junction_member_write_plan")
            and argument.children[1].type
            not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}
        ):
            self._release_managed(value, self._analysis["node_types"].get(id(argument.children[1])))
        self._release_call_temporaries([])
        return result

    def _emit_builtin_len(self, node: ASTNode, llvm_type: ir.Type) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("len requires exactly one argument")
        argument = node.children[0]
        semantic_type = self._node_semantic_type(argument)
        int64 = ir.IntType(64)
        fixed_tuple = isinstance(semantic_type, TupleType) and not semantic_type.variadic
        if isinstance(semantic_type, ArrayType) or fixed_tuple:
            value = self._emit_expression(argument, semantic_type)
            self._release_len_argument(argument, value, semantic_type)
            count = semantic_type.length if isinstance(semantic_type, ArrayType) else len(semantic_type.elements)
            return ir.Constant(int64, count)
        if semantic_type == STRING:
            runtime_name = "sigil_string_scalar_length"
        elif isinstance(semantic_type, TupleType):
            runtime_name = "sigil_tuple_len"
        elif isinstance(semantic_type, CollectionType):
            runtime_name = "sigil_set_len" if semantic_type.name.startswith("set[") else "sigil_list_len"
        elif isinstance(semantic_type, MapType):
            runtime_name = "sigil_map_len"
        else:
            raise self._error(f"len does not support argument type {semantic_type}")
        value = self._emit_expression(argument)
        if runtime_name == "sigil_list_len":
            runtime = length_function(self.module, "list")
        else:
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name=runtime_name
            )
        result = self._builder.call(runtime, (value,), name="length")
        self._release_len_argument(argument, value, semantic_type)
        return result

    def _release_len_argument(self, argument: ASTNode, value: ir.Value, semantic_type: object) -> None:
        if not self._junction_expression_is_borrowed(argument):
            self._release_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
        self._release_junction_write_argument(argument, value)

    def _release_junction_write_argument(self, argument: ASTNode, value: ir.Value) -> None:
        if not self._junction_member_write_result_owned(argument):
            return
        source = argument.children[1]
        source_type = self._node_semantic_type(source)
        self._release_managed(value, source_type)
