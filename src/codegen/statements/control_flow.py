"""Control-flow statement lowering mixins."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.contracts.loops import body_of, checks_of
from src.analyzer.types import ArrayType, BOOL, BYTE, CHAR, ClassType, CollectionType, INT32, INT64
from src.analyzer.types import IteratorType, JunctionType, RangeType, ResultType, STRING
from src.codegen.statements.ownership import OwnershipCodegenMixin
from src.parser.schema import ASTType


class ControlFlowCodegenMixin(OwnershipCodegenMixin):
    def _emit_for(self, node, function_name: str, is_main: bool = False) -> bool:
        iterators = node.value if isinstance(node.value, list) else []
        iterable_index = len(iterators)
        iterable_node = node.children[iterable_index]
        iterable_type = self._analysis["node_types"].get(id(iterable_node))
        snapshot = self._cleanup_snapshot()
        self._push_for_scope_snapshot(snapshot)
        previous_locals, previous_semantic_types = self._locals.copy(), self._local_semantic_types.copy()
        if node.metadata.get("generator_cursor"):
            cursor = self._generator_cursor(iterable_node, iterable_type.element)  # type: ignore[attr-defined]
            terminated = self._emit_for_iterator(iterators, cursor, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, RangeType):
            terminated = self._emit_for_range(iterators, iterable_node, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, ArrayType):
            terminated = self._emit_for_array(iterators, iterable_node, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, CollectionType):
            terminated = self._emit_for_collection(
                iterators, iterable_node, node, iterable_index, function_name, is_main
            )
        elif isinstance(iterable_type, IteratorType):
            terminated = self._emit_for_iterator(iterators, iterable_node, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, JunctionType):
            terminated = self._emit_for_junction(iterators, iterable_node, node, iterable_index, function_name, is_main)
        elif iterable_type == STRING:
            terminated = self._emit_for_string(iterators, iterable_node, node, iterable_index, function_name, is_main)
        else:
            raise self._error(f"for-loop codegen does not support iterable type {iterable_type}")
        self._release_tracked_since(snapshot)
        self._discard_tracked_since(snapshot)
        self._locals = previous_locals
        self._local_semantic_types = previous_semantic_types
        self._for_scope_snapshots.pop()
        return terminated

    def _emit_for_junction(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        if len(iterators) != 1:
            raise self._error("Junction iteration requires one binding")
        junction_type = self._substitute_type(self._analysis["node_types"][id(iterable_node)], self._type_substitutions)
        source = self._emit_expression(iterable_node, junction_type)
        self._forget_expression_temporary(source)  # type: ignore[attr-defined]
        source_slot = self._entry_alloca(self._llvm_type(junction_type), "for_junction_source")
        self._builder.store(source, source_slot)
        if self._junction_expression_is_borrowed(iterable_node):
            self._retain_managed(source, junction_type)
        self._track_managed_local(source_slot, junction_type)
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        index_slot = self._entry_alloca(ir.IntType(64), "for_junction_index")
        self._builder.store(ir.Constant(ir.IntType(64), 0), index_slot)
        condition_block = self._builder.function.append_basic_block("for_junction_cond")
        body_block = self._builder.function.append_basic_block("for_junction_body")
        step_block = self._builder.function.append_basic_block("for_junction_step")
        exit_block = self._builder.function.append_basic_block("for_junction_exit")
        self._builder.branch(condition_block)
        self._builder.position_at_end(condition_block)
        self._emit_loop_checks(node)  # type: ignore[attr-defined]
        current_index = self._builder.load(index_slot, name="for_junction_current_index")
        pointer = ir.IntType(8).as_pointer()
        length_runtime = self.module.globals.get("sigil_junction_length") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name="sigil_junction_length"
        )
        length = self._builder.call(length_runtime, (self._builder.load(source_slot),), name="for_junction_length")
        condition = self._builder.icmp_unsigned("<", current_index, length, name="for_junction_condition")
        self._builder.cbranch(condition, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        binding = iterators[0]
        if binding.value != "_":
            view_runtime = self.module.globals.get("sigil_junction_single") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer, ir.IntType(64))), name="sigil_junction_single"
            )
            view = self._builder.call(
                view_runtime, (self._builder.load(source_slot), current_index), name="for_junction_view"
            )
            view_type = JunctionType(junction_type.mode, junction_type.members)
            binding_slot = self._entry_alloca(self._llvm_type(view_type), str(binding.value))
            self._builder.store(view, binding_slot)
            self._locals[str(binding.value)] = binding_slot
            self._local_semantic_types[str(binding.value)] = view_type
            self._track_managed_local(binding_slot, view_type)
        body_terminated = self._emit_function_block(body_of(node), function_name, is_main=is_main)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot, clear=True)
            self._discard_tracked_since(body_snapshot)
            self._builder.branch(step_block)
        else:
            self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(step_block)
        incremented = self._builder.add(current_index, ir.Constant(ir.IntType(64), 1), name="for_junction_step_value")
        self._builder.store(incremented, index_slot)
        self._builder.branch(condition_block)
        self._builder.position_at_end(exit_block)
        return False

    def _emit_for_iterator(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        iterator_type = self._analysis["node_types"][id(iterable_node)]
        iterator = self._emit_expression(iterable_node, iterator_type)
        self._forget_expression_temporary(iterator)  # type: ignore[attr-defined]
        if self._junction_expression_is_borrowed(iterable_node):
            self._retain_managed(iterator, iterator_type)
        element_type = iterator_type.element
        element_llvm = self._llvm_type(element_type)
        output = self._entry_alloca(element_llvm, "iterator_element")
        iterator_slot = self._entry_alloca(ir.IntType(8).as_pointer(), "iterator_cursor")
        self._builder.store(iterator, iterator_slot)
        iterator_snapshot = self._cleanup_snapshot()
        self._track_managed_local(iterator_slot, iterator_type)
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        status = ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
        runtime = self.module.globals.get("sigil_iterator_next") or ir.Function(
            self.module, status, name="sigil_iterator_next"
        )
        cond_block = self._builder.function.append_basic_block("iterator_cond")
        body_block = self._builder.function.append_basic_block("iterator_body")
        error_block = self._builder.function.append_basic_block("iterator_error")
        exit_block = self._builder.function.append_basic_block("iterator_exit")
        index_slot = None
        if len(iterators) == 2:
            index_slot = self._entry_alloca(ir.IntType(64), "iterator_index")
            self._builder.store(ir.Constant(ir.IntType(64), 0), index_slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        self._emit_loop_checks(node)  # type: ignore[attr-defined]
        current_iterator = self._builder.load(iterator_slot, name="iterator_cursor_value")
        current_status = self._builder.call(
            runtime, (current_iterator, self._void_pointer(output)), name="iterator_status"
        )
        yielded = self._builder.icmp_unsigned("==", current_status, ir.Constant(ir.IntType(8), 1))
        has_error = self._builder.icmp_unsigned("==", current_status, ir.Constant(ir.IntType(8), 2))
        status_block = self._builder.function.append_basic_block("iterator_status")
        self._builder.cbranch(yielded, body_block, status_block)
        self._builder.position_at_end(status_block)
        self._builder.cbranch(has_error, error_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        if index_slot is not None:
            index_name = iterators[0].value
            index, index_type = self._iterator_loop_index(node, self._builder.load(index_slot))  # type: ignore[attr-defined]
            binding_slot = self._entry_alloca(index.type, index_name)
            self._builder.store(index, binding_slot)
            self._locals[index_name] = binding_slot
            self._local_semantic_types[index_name] = index_type
        value_name = iterators[-1].value
        value_slot = self._entry_alloca(element_llvm, value_name)
        self._builder.store(self._builder.load(output), value_slot)
        self._locals[value_name] = value_slot
        self._local_semantic_types[value_name] = element_type
        self._track_managed_local(value_slot, element_type)
        saved_scope = self._save_local_scope()
        step_block = self._builder.function.append_basic_block("iterator_step")
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        body_terminated = self._emit_function_block(body_of(node), function_name, is_main=is_main)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot, clear=True)
            self._discard_tracked_since(body_snapshot)
            self._builder.branch(step_block)
        else:
            self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(step_block)
        if index_slot is not None:
            next_index = self._builder.add(self._builder.load(index_slot), ir.Constant(ir.IntType(64), 1))
            self._builder.store(next_index, index_slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(error_block)
        return_type = getattr(self, "_current_return_type", None)
        handler = getattr(self, "_active_try_handler", None)
        if handler is not None and handler.get("dispatch") is not None:
            self._release_superseded_finally_values(handler)  # type: ignore[attr-defined]
            error_runtime = self.module.globals.get("sigil_pipeline_error") or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
                name="sigil_pipeline_error",
            )
            error = self._builder.call(error_runtime, (current_iterator,), name="iterator_error")
            self._unwind_to_handler(handler, iterator_snapshot)  # type: ignore[attr-defined]
            error = self._coerce_option_payload(error, handler["error_type"], source_type=ClassType("PipelineError"))
            self._builder.store(error, handler["error_slot"])
            self._builder.branch(handler["dispatch"])
        elif isinstance(return_type, ResultType):
            self._release_superseded_finally_values()  # type: ignore[attr-defined]
            error_runtime = self.module.globals.get("sigil_pipeline_error") or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
                name="sigil_pipeline_error",
            )
            error = self._builder.call(error_runtime, (current_iterator,), name="iterator_error")
            result = ir.Constant(self._llvm_type(return_type), None)
            result = self._builder.insert_value(result, ir.Constant(ir.IntType(8), 0), 0)
            if isinstance(return_type.error, ClassType) and return_type.error.name == "PipelineError":
                error = self._builder.bitcast(error, self._llvm_type(return_type.error))
                result = self._builder.insert_value(result, error, 2)
            self._release_lists()
            if is_main:
                self._builder.ret(self._main_result_status(result))
            else:
                self._builder.ret(result)
        elif is_main:
            self._release_lists()
            self._builder.ret(ir.Constant(ir.IntType(32), 1))
        else:
            self._builder.branch(exit_block)
        self._builder.position_at_end(exit_block)
        return False

    def _emit_for_range(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        """Lower a `for i in <range>` loop.

        Handles RANGE_EXPRESSION without explicit step and CALL_EXPRESSION
        returning a struct of {start, stop, step}.
        """
        iterable_type = self._analysis["node_types"][id(iterable_node)]
        element_type = iterable_type.element
        inclusive = getattr(iterable_type, "inclusive", False)
        if iterable_node.type == ASTType.RANGE_EXPRESSION:
            start = self._emit_expression(iterable_node.children[0], element_type)
            stop = self._emit_expression(iterable_node.children[1], element_type)
            if element_type == BYTE:
                start = self._builder.zext(start, ir.IntType(32))
                stop = self._builder.zext(stop, ir.IntType(32))
        else:
            start = ir.Constant(self._llvm_type(element_type), 0)
            range_struct = self._emit_expression(iterable_node)
            range_struct_value = self._builder.load(range_struct, name="range_value")
            start = self._builder.extract_value(range_struct_value, 0, name="range_start")
            stop = self._builder.extract_value(range_struct_value, 1, name="range_stop")
            step = self._builder.extract_value(range_struct_value, 2, name="range_step")
            inclusive = self._builder.extract_value(range_struct_value, 3, name="range_inclusive")
            if iterable_node.type == ASTType.CALL_EXPRESSION:
                self._release_expression_temporary(range_struct, iterable_type)  # type: ignore[attr-defined]
            return self._emit_for_range_dispatch(
                iterators,
                iterable_node,
                node,
                iterable_index,
                function_name,
                is_main,
                element_type,
                start,
                stop,
                step,
                inclusive,
            )
        is_negative = self._builder.icmp_signed(">", start, stop, name="range_neg")
        default_step_neg = ir.Constant(start.type, -1)
        default_step_pos = ir.Constant(start.type, 1)
        step = self._builder.select(is_negative, default_step_neg, default_step_pos, name="range_step")
        return self._emit_for_range_dispatch(
            iterators,
            iterable_node,
            node,
            iterable_index,
            function_name,
            is_main,
            element_type,
            start,
            stop,
            step,
            inclusive,
        )

    def _emit_for_range_dispatch(
        self,
        iterators,
        iterable_node,
        node,
        iterable_index,
        function_name,
        is_main,
        element_type,
        start,
        stop,
        step,
        inclusive=False,
    ) -> bool:
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        iterator = iterators[0]
        induction_slot = self._entry_alloca(start.type, "for_induction")
        self._builder.store(start, induction_slot)
        element_llvm_type = self._llvm_type(element_type)
        binding_slot = self._entry_alloca(element_llvm_type, iterator.value)
        self._locals[iterator.value] = binding_slot
        self._local_semantic_types[iterator.value] = element_type
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        step_zero = self._builder.icmp_signed("==", step, ir.Constant(step.type, 0), name="step_zero")
        cond_eval_block = self._builder.function.append_basic_block("for_cond_eval")
        zero_step_block = self._builder.function.append_basic_block("trap_zero_step")
        self._builder.cbranch(step_zero, zero_step_block, cond_eval_block)
        trap_builder = ir.IRBuilder(zero_step_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(cond_eval_block)
        current = self._builder.load(induction_slot, name="for_current")
        self._emit_range_checks(node, current, binding_slot)  # type: ignore[attr-defined]
        step_positive = self._builder.icmp_signed(">", step, ir.Constant(step.type, 0), name="step_pos")
        if isinstance(inclusive, ir.Value):
            is_inclusive = self._builder.icmp_unsigned("!=", inclusive, ir.Constant(inclusive.type, 0))
            cond_pos = self._builder.select(
                is_inclusive,
                self._builder.icmp_signed("<=", current, stop),
                self._builder.icmp_signed("<", current, stop),
            )
            cond_neg = self._builder.select(
                is_inclusive,
                self._builder.icmp_signed(">=", current, stop),
                self._builder.icmp_signed(">", current, stop),
            )
        else:
            positive_operator = "<=" if inclusive else "<"
            negative_operator = ">=" if inclusive else ">"
            cond_pos = self._builder.icmp_signed(positive_operator, current, stop, name="for_cond_pos")
            cond_neg = self._builder.icmp_signed(negative_operator, current, stop, name="for_cond_neg")
        cond = self._builder.select(step_positive, cond_pos, cond_neg, name="for_cond")
        self._builder.cbranch(cond, body_block, exit_block)
        self._builder.position_at_end(body_block)
        value = self._builder.trunc(current, element_llvm_type) if current.type != element_llvm_type else current
        self._builder.store(value, binding_slot)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        body_terminated = self._emit_function_block(body_of(node), function_name, is_main)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot, clear=True)
            self._discard_tracked_since(body_snapshot)
            self._builder.branch(step_block)
        else:
            self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(step_block)
        current_for_step = self._builder.load(induction_slot, name="for_current")
        overflow_type = ir.LiteralStructType([current_for_step.type, ir.IntType(1)])
        add_name = f"llvm.sadd.with.overflow.i{current_for_step.type.width}"
        add_runtime = self.module.globals.get(add_name) or ir.Function(
            self.module, ir.FunctionType(overflow_type, (current_for_step.type, current_for_step.type)), name=add_name
        )
        stepped = self._builder.call(add_runtime, (current_for_step, step), name="for_step_result")
        incremented = self._builder.extract_value(stepped, 0, name="for_step_value")
        overflowed = self._builder.extract_value(stepped, 1, name="for_step_overflow")
        next_block = self._builder.function.append_basic_block("for_step_next")
        overflow_block = exit_block
        if checks_of(node):
            overflow_block = self._builder.function.append_basic_block("for_step_overflow")
        self._builder.cbranch(overflowed, overflow_block, next_block)
        if checks_of(node):
            self._builder.position_at_end(overflow_block)
            self._emit_loop_checks(node, value=False)  # type: ignore[attr-defined]
            self._builder.branch(exit_block)
        self._builder.position_at_end(next_block)
        self._builder.store(incremented, induction_slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(exit_block)
        return body_terminated and False

    def _emit_for_collection(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        """Lower `for x in list[T]` or `for idx, val in list[T]`."""
        element_type = self._analysis["node_types"].get(id(iterable_node))
        collection_kind = "set" if element_type.name.startswith("set[") else "list"
        if not element_type.name.startswith(("list[", "set[")):
            raise self._error("Collection iteration requires list or set")
        collection_ptr = self._emit_expression(iterable_node, element_type)
        # The loop owns its collection: it may be a temporary, or a variable that the body reassigns.
        self._forget_expression_temporary(collection_ptr)  # type: ignore[attr-defined]
        if self._junction_expression_is_borrowed(iterable_node):
            self._retain_managed(collection_ptr, element_type)  # type: ignore[attr-defined]
        collection_slot = self._entry_alloca(self._llvm_type(element_type), "for_collection")  # type: ignore[attr-defined]
        self._builder.store(collection_ptr, collection_slot)  # type: ignore[attr-defined]
        self._track_managed_local(collection_slot, element_type)  # type: ignore[attr-defined]
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        index_slot = self._entry_alloca(ir.IntType(32), "for_index")
        self._builder.store(ir.Constant(ir.IntType(32), 0), index_slot)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        self._emit_loop_checks(node)  # type: ignore[attr-defined]
        current_index = self._builder.load(index_slot, name="for_idx")
        length_call_name = f"sigil_{collection_kind}_len"
        length_runtime = self.module.globals.get(length_call_name) or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(64), [ir.IntType(8).as_pointer()]),
            name=length_call_name,
        )
        length = self._builder.call(length_runtime, (collection_ptr,), name="for_len")
        length_trunc = self._builder.trunc(length, ir.IntType(32), name="for_len_trunc")
        cond = self._builder.icmp_signed("<", current_index, length_trunc, name="for_cond")
        self._builder.cbranch(cond, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        get_call_name = f"sigil_{collection_kind}_get"
        element_llvm_type = self._collection_element_llvm_type(element_type.element)
        get_runtime = self.module.globals.get(get_call_name) or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), [ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(8).as_pointer()]),
            name=get_call_name,
        )
        length_for_call = self._builder.sext(current_index, ir.IntType(64), name="for_idx_i64")
        element_slot = self._entry_alloca(element_llvm_type, "for_elem_storage")
        self._builder.call(get_runtime, (collection_ptr, length_for_call, self._void_pointer(element_slot)))
        element = self._builder.load(element_slot, name="for_elem")
        if element_type.element == BOOL:
            element = self._builder.trunc(element, ir.IntType(1), name="bool_element")
        body_snapshot = self._cleanup_snapshot()
        if len(iterators) == 2:
            idx_slot = self._entry_alloca(ir.IntType(32), iterators[0].value)
            self._builder.store(current_index, idx_slot)
            self._locals[iterators[0].value] = idx_slot
            self._local_semantic_types[iterators[0].value] = INT32
            val_slot = self._entry_alloca(self._llvm_type(element_type.element), iterators[1].value)
            self._builder.store(element, val_slot)
            self._locals[iterators[1].value] = val_slot
            self._local_semantic_types[iterators[1].value] = element_type.element
        else:
            self._locals[iterators[0].value] = self._entry_alloca(
                self._llvm_type(element_type.element), iterators[0].value
            )
            self._builder.store(element, self._locals[iterators[0].value])
            self._local_semantic_types[iterators[0].value] = element_type.element
        self._track_managed_local(self._locals[iterators[-1].value], element_type.element)
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        body_terminated = self._emit_function_block(body_of(node), function_name, is_main=is_main)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot, clear=True)
            self._discard_tracked_since(body_snapshot)
            self._builder.branch(step_block)
        else:
            self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(step_block)
        incremented = self._builder.add(current_index, ir.Constant(ir.IntType(32), 1), name="for_step_value")
        self._builder.store(incremented, index_slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(exit_block)
        return False

    def _emit_for_array(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        array_type = self._substitute_type(self._analysis["node_types"][id(iterable_node)], self._type_substitutions)
        array_value = self._emit_expression(iterable_node, array_type)
        self._forget_expression_temporary(array_value)  # type: ignore[attr-defined]
        array_slot = self._entry_alloca(ir.IntType(8).as_pointer(), "for_array")
        self._builder.store(array_value, array_slot)
        if self._operand_is_borrowed(iterable_node):
            self._retain_managed(array_value, array_type)
        self._track_managed_local(array_slot, array_type)
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        index_slot = self._entry_alloca(ir.IntType(32), "for_index")
        self._builder.store(ir.Constant(ir.IntType(32), 0), index_slot)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        self._emit_loop_checks(node)  # type: ignore[attr-defined]
        current_index = self._builder.load(index_slot, name="for_idx")
        condition = self._builder.icmp_unsigned("<", current_index, ir.Constant(ir.IntType(32), array_type.length))
        self._builder.cbranch(condition, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        runtime_element_type = self._collection_element_llvm_type(array_type.element)
        element_slot = self._entry_alloca(runtime_element_type, "for_array_element")
        array_runtime = self.module.globals.get("sigil_array_get") or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8),
                (ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(8).as_pointer()),
            ),
            name="sigil_array_get",
        )
        wide_index = self._builder.zext(current_index, ir.IntType(64), name="for_array_index")
        found = self._builder.call(
            array_runtime,
            (self._builder.load(array_slot), wide_index, self._void_pointer(element_slot)),
        )
        self._trap_on_runtime_failure(found, "array_get")
        element = self._builder.load(element_slot, name="for_elem")
        if array_type.element == BOOL:
            element = self._builder.trunc(element, ir.IntType(1), name="for_bool_elem")
        if len(iterators) == 2:
            idx_slot = self._entry_alloca(ir.IntType(32), iterators[0].value)
            self._builder.store(current_index, idx_slot)
            self._locals[iterators[0].value] = idx_slot
            self._local_semantic_types[iterators[0].value] = INT32
            value_name = iterators[1].value
        else:
            value_name = iterators[0].value
        value_slot = self._entry_alloca(self._llvm_type(array_type.element), value_name)
        self._builder.store(element, value_slot)
        self._locals[value_name] = value_slot
        self._local_semantic_types[value_name] = array_type.element
        self._track_managed_local(value_slot, array_type.element)
        body_terminated = self._emit_function_block(body_of(node), function_name, is_main=is_main)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot, clear=True)
            self._discard_tracked_since(body_snapshot)
            self._builder.branch(step_block)
        else:
            self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(step_block)
        incremented = self._builder.add(current_index, ir.Constant(ir.IntType(32), 1), name="for_step_value")
        self._builder.store(incremented, index_slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(exit_block)
        return False

    def _emit_string_next_scalar(self, source, byte_offset_slot, scalar):
        byte_offset = self._builder.load(byte_offset_slot)
        runtime = self.module.globals.get("sigil_string_next_scalar") or ir.Function(
            self.module,
            ir.FunctionType(byte_offset.type, (source.type, byte_offset.type, scalar.type)),
            name="sigil_string_next_scalar",
        )
        next_offset = self._builder.call(runtime, (source, byte_offset, scalar))
        self._trap_on_runtime_failure(next_offset, "string_next_scalar")
        self._builder.store(next_offset, byte_offset_slot)

    def _emit_for_string(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        string_value = self._emit_expression(iterable_node, self._analysis["node_types"].get(id(iterable_node)))
        self._forget_expression_temporary(string_value)  # type: ignore[attr-defined]
        if self._junction_expression_is_borrowed(iterable_node):
            self._retain_managed(string_value, STRING)  # type: ignore[attr-defined]
        string_slot = self._entry_alloca(string_value.type, "for_string_source")
        self._builder.store(string_value, string_slot)
        self._track_managed_local(string_slot, STRING)
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        index_slot = self._entry_alloca(ir.IntType(64), "for_index")
        self._builder.store(ir.Constant(ir.IntType(64), 0), index_slot)
        byte_offset = self._entry_alloca(ir.IntType(64), "for_string_byte_offset")
        self._builder.store(ir.Constant(ir.IntType(64), 0), byte_offset)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        self._emit_loop_checks(node)  # type: ignore[attr-defined]
        current_index = self._builder.load(index_slot, name="for_idx")
        length_runtime = self.module.globals.get("sigil_string_scalar_length") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(64), [ir.IntType(8).as_pointer()]),
            name="sigil_string_scalar_length",
        )
        length = self._builder.call(length_runtime, (string_value,), name="for_len")
        cond = self._builder.icmp_signed("<", current_index, length, name="for_cond")
        self._builder.cbranch(cond, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        scalar = self._entry_alloca(ir.IntType(32), "for_scalar")
        self._emit_string_next_scalar(string_value, byte_offset, scalar)
        if len(iterators) == 2:
            idx_slot = self._entry_alloca(ir.IntType(64), iterators[0].value)
            self._builder.store(current_index, idx_slot)
            self._locals[iterators[0].value] = idx_slot
            self._local_semantic_types[iterators[0].value] = INT64
            scalar_slot = self._entry_alloca(ir.IntType(32), iterators[1].value)
            self._builder.store(self._builder.load(scalar), scalar_slot)
            self._locals[iterators[1].value] = scalar_slot
            self._local_semantic_types[iterators[1].value] = CHAR
        else:
            self._locals[iterators[0].value] = self._entry_alloca(ir.IntType(32), iterators[0].value)
            self._builder.store(self._builder.load(scalar), self._locals[iterators[0].value])
            self._local_semantic_types[iterators[0].value] = CHAR
        body_terminated = self._emit_function_block(body_of(node), function_name, is_main=is_main)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot, clear=True)
            self._discard_tracked_since(body_snapshot)
            self._builder.branch(step_block)
        else:
            self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(step_block)
        incremented = self._builder.add(current_index, ir.Constant(ir.IntType(64), 1), name="for_step_value")
        self._builder.store(incremented, index_slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(exit_block)
        return False

    def _emit_loop(self, node, function_name: str, is_main: bool = False) -> bool:
        """Lower a `loop:` or `loop <bool>:` statement.

        The CFG has three blocks: ``loop_cond`` (optional), ``loop_body``,
        and ``loop_exit``. ``break`` and ``continue`` target the nearest
        loop via ``_loop_targets``. The optional condition is re-evaluated
        at the top of every iteration; ``continue`` jumps straight back to
        the condition recheck.

        An unconditional loop can fall through only via a reachable ``break``.
        """
        body_block = self._builder.function.append_basic_block("loop_body")
        exit_block = self._builder.function.append_basic_block("loop_exit")
        if node.value is None:
            condition_block = body_block
            self._builder.branch(body_block)
        else:
            condition_block = self._builder.function.append_basic_block("loop_cond")
            self._builder.branch(condition_block)
            self._builder.position_at_end(condition_block)
            self._emit_loop_checks(node)  # type: ignore[attr-defined]
            temporary_count = len(getattr(self, "_expression_temporaries", ()))
            condition = self._emit_expression(node.value, BOOL)
            for temporary, kind in reversed(getattr(self, "_expression_temporaries", ())[temporary_count:]):
                self._release_expression_temporary(temporary, kind)  # type: ignore[attr-defined]
            self._builder.cbranch(condition, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        previous_targets = list(self._loop_targets)
        self._loop_targets.append((condition_block, exit_block, body_snapshot))
        try:
            with self._handler_scope(body_snapshot):
                body_terminated = self._emit_function_block(
                    node.children if node.value is None else body_of(node), function_name, is_main
                )
        finally:
            self._loop_targets.pop()
            self._loop_targets[:] = previous_targets
            self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot, clear=True)
            self._builder.branch(condition_block)
        self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(exit_block)
        if node.value is None and not (
            node.metadata.get("loop_can_break", True)
            and any(
                block.terminator is not None and exit_block in block.terminator.operands
                for block in self._builder.function.basic_blocks
            )
        ):
            self._builder.unreachable()
            return True
        return False

    def _element_suffix(self, element_type) -> str:
        from src.analyzer.types import BOOL, FLOAT32, FLOAT64, INT32, INT64

        if element_type == INT32:
            return "i32"
        if element_type == INT64:
            return "i64"
        if element_type == FLOAT32:
            return "f32"
        if element_type == FLOAT64:
            return "f64"
        if element_type == BOOL:
            return "bool"
        raise self._error(f"for-loop codegen does not support element type {element_type}")

    def _emit_conditional(self, node, function_name: str, is_main: bool = False) -> bool:
        merge_block = self._builder.function.append_basic_block("if_merge")
        tracked_before_branches = self._save_managed_tracking()  # type: ignore[attr-defined]
        previous_views = getattr(self, "_junction_branch_view_slots", {})
        branch_terminations = []
        has_else = False
        narrowing = None
        has_direct_else = len(node.children) == 2 and node.children[1].type == ASTType.ELSE_STATEMENT
        if (len(node.children) == 1 or has_direct_else) and node.children[0].type != ASTType.ELSE_STATEMENT:
            narrowing = self._junction_narrowing_source(node.children[0].value)
        mask = mask_type = None
        narrowing_source = None
        if narrowing is not None:
            source_name, source_type = narrowing
            source_slot = self._junction_receiver_slot(source_name)
            if source_slot is None:
                raise self._error(f"Cannot lower unresolved junction '{source_name}'")
            narrowing_source = self._builder.load(source_slot, name=f"{source_name}_junction_snapshot")
            self._retain_managed(narrowing_source, source_type)
            mask = self._emit_expression(node.children[0].value)
            mask_type = self._analysis["node_types"][id(node.children[0].value)]
            collapse = self.module.globals.get("sigil_junction_collapse_bool") or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(),)),
                name="sigil_junction_collapse_bool",
            )
            condition = self._builder.trunc(
                self._builder.call(collapse, (mask,), name="junction_if_collapse"), ir.IntType(1)
            )
        for branch in node.children:
            if branch.type == ASTType.ELSE_STATEMENT:
                has_else = True
                snapshot = self._cleanup_snapshot()
                saved_temporaries = list(getattr(self, "_expression_temporaries", []))
                saved_scope = self._save_local_scope()
                if narrowing is not None:
                    self._bind_junction_branch_view(narrowing, narrowing_source, mask, keep_true=False)
                    self._release_managed(mask, mask_type)
                    self._release_managed(narrowing_source, source_type)
                with self._handler_scope(snapshot):
                    terminated = self._emit_function_block(branch.children, function_name, is_main)
                self._restore_local_scope(saved_scope)
                self._junction_branch_view_slots = previous_views
                branch_terminations.append(terminated)
                if not terminated:
                    self._release_branch_locals(snapshot)
                    self._builder.branch(merge_block)
                self._discard_tracked_since(snapshot)
                setattr(self, "_expression_temporaries", saved_temporaries)
                self._restore_managed_tracking(tracked_before_branches)  # type: ignore[attr-defined]
                break

            then_block = self._builder.function.append_basic_block("if_then")
            next_block = self._builder.function.append_basic_block("if_next")
            branch_condition = condition if narrowing is not None else self._emit_expression(branch.value, BOOL)
            self._drain_expression_temporaries()  # type: ignore[attr-defined]
            self._builder.cbranch(branch_condition, then_block, next_block)

            self._builder.position_at_end(then_block)
            snapshot = self._cleanup_snapshot()
            saved_temporaries = list(getattr(self, "_expression_temporaries", []))
            saved_scope = self._save_local_scope()
            if narrowing is not None:
                self._bind_junction_branch_view(narrowing, narrowing_source, mask, keep_true=True)
                self._release_managed(mask, mask_type)
                self._release_managed(narrowing_source, source_type)
            with self._handler_scope(snapshot):
                terminated = self._emit_function_block(branch.children, function_name, is_main)
            self._restore_local_scope(saved_scope)
            self._junction_branch_view_slots = previous_views
            branch_terminations.append(terminated)
            if not terminated:
                self._release_branch_locals(snapshot)
                self._builder.branch(merge_block)
            self._discard_tracked_since(snapshot)
            setattr(self, "_expression_temporaries", saved_temporaries)
            self._restore_managed_tracking(tracked_before_branches)  # type: ignore[attr-defined]
            self._builder.position_at_end(next_block)

        if not has_else:
            if narrowing is not None:
                self._builder.position_at_end(next_block)
                self._release_managed(mask, mask_type)
                self._release_managed(narrowing_source, source_type)
            self._builder.branch(merge_block)
            branch_terminations.append(False)

        if all(branch_terminations):
            self._builder.function.basic_blocks.remove(merge_block)
            return True

        self._builder.position_at_end(merge_block)
        return False

    def _junction_narrowing_source(self, condition):
        if (
            condition is None
            or condition.type not in {ASTType.BINARY_EXPRESSION, ASTType.LOGICAL_EXPRESSION}
            or len(condition.children) != 2
        ):
            return None
        left, right = condition.children
        if left.type != ASTType.IDENTIFIER:
            return None
        source_type = self._analysis["node_types"].get(id(left))
        right_type = self._analysis["node_types"].get(id(right))
        if (
            not isinstance(source_type, JunctionType)
            or isinstance(right_type, JunctionType)
            or any(isinstance(member, JunctionType) for member in source_type.members)
        ):
            return None
        operator = condition.value[1] if isinstance(condition.value, list) else condition.value
        operator = getattr(operator, "value", operator)
        if operator not in {"==", "!=", "<", "<=", ">", ">="}:
            return None
        return str(left.value), source_type

    def _bind_junction_branch_view(self, narrowing, source, mask, *, keep_true: bool) -> None:
        name, semantic_type = narrowing
        pointer = ir.IntType(8).as_pointer()
        filter_function = self.module.globals.get("sigil_junction_filter") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer, pointer, ir.IntType(8))), name="sigil_junction_filter"
        )
        filtered = self._builder.call(
            filter_function,
            (source, mask, ir.Constant(ir.IntType(8), int(keep_true))),
            name="junction_branch_view",
        )
        slot = self._entry_alloca(self._llvm_type(semantic_type), f"{name}_junction_view")
        self._builder.store(filtered, slot)
        self._locals[name] = slot
        self._local_semantic_types[name] = semantic_type
        self._junction_branch_view_slots = {**getattr(self, "_junction_branch_view_slots", {}), name: slot}
        self._track_managed_local(slot, semantic_type)
