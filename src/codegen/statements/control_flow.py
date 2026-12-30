"""Control-flow statement lowering mixins."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.core_protocols import PIPELINE_ERROR
from src.analyzer.contracts.loops import body_of, checks_of
from src.analyzer.iterables import iterated_element
from src.analyzer.types import ArrayType, BOOL, BYTE, CHAR, CollectionType, INT64, MapType
from src.analyzer.types import IteratorType, JunctionType, RangeType, ResultType, STRING
from src.codegen.element_access import access_function, length_function, string_field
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
            element = iterated_element(iterable_type)
            cursor = self._generator_cursor(iterable_node, element)  # type: ignore[attr-defined]
            terminated = self._emit_for_iterator(iterators, cursor, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, RangeType):
            terminated = self._emit_for_range(iterators, iterable_node, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, ArrayType):
            terminated = self._emit_for_array(iterators, iterable_node, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, (CollectionType, MapType)):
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
            view = self._emit_junction_single(self._builder.load(source_slot), current_index, "for_junction_view")  # type: ignore[attr-defined]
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
            index = self._builder.load(index_slot)
            binding_slot = self._entry_alloca(index.type, index_name)
            self._builder.store(index, binding_slot)
            self._locals[index_name] = binding_slot
            self._local_semantic_types[index_name] = INT64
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
            error = self._emit_pipeline_error(current_iterator)  # type: ignore[attr-defined]
            self._unwind_to_handler(handler, iterator_snapshot)  # type: ignore[attr-defined]
            error = self._widen_error(error, PIPELINE_ERROR, handler["error_type"])  # type: ignore[attr-defined]
            self._builder.store(error, handler["error_slot"])
            self._builder.branch(handler["dispatch"])
        elif isinstance(return_type, ResultType):
            self._release_superseded_finally_values()  # type: ignore[attr-defined]
            error = self._emit_pipeline_error(current_iterator)  # type: ignore[attr-defined]
            result = ir.Constant(self._llvm_type(return_type), None)
            result = self._builder.insert_value(result, ir.Constant(ir.IntType(8), 0), 0)
            error = self._widen_error(error, PIPELINE_ERROR, return_type.error)  # type: ignore[attr-defined]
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
        """Lower a `for i in <range>` loop."""
        iterator = iterators[0]
        range_type = self._analysis["node_types"][id(iterable_node)]
        element_type = range_type.element
        start, step, entered, more = self._emit_range_trip(iterable_node, range_type)
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        element_llvm_type = self._llvm_type(element_type)
        binding_slot = self._entry_alloca(element_llvm_type, iterator.value)
        self._locals[iterator.value] = binding_slot
        self._local_semantic_types[iterator.value] = element_type
        entry = self._builder.block
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        current = self._builder.phi(start.type, name="for_current")
        remaining = self._builder.phi(start.type, name="for_more")
        active = self._builder.phi(entered.type, name="for_active")
        current.add_incoming(start, entry)
        remaining.add_incoming(more, entry)
        active.add_incoming(entered, entry)
        self._emit_range_checks(node, current, binding_slot)  # type: ignore[attr-defined]
        self._builder.cbranch(active, body_block, exit_block)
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
        if checks_of(node):
            # The final check sees the first value outside the range, if that value fits.
            stepped = self._builder.sadd_with_overflow(current, step)
            following = self._builder.extract_value(stepped, 0)
            overflow = self._builder.function.append_basic_block("for_step_overflow")
            next_block = self._builder.function.append_basic_block("for_step_next")
            self._builder.cbranch(self._builder.extract_value(stepped, 1), overflow, next_block)
            self._builder.position_at_end(overflow)
            self._emit_loop_checks(node, value=False)  # type: ignore[attr-defined]
            self._builder.branch(exit_block)
            self._builder.position_at_end(next_block)
        else:
            # Only the unused value after the last iteration can wrap.
            following = self._builder.add(current, step, name="for_step_value")
        current.add_incoming(following, self._builder.block)
        remaining.add_incoming(self._builder.sub(remaining, ir.Constant(start.type, 1)), self._builder.block)
        active.add_incoming(
            self._builder.icmp_unsigned("!=", remaining, ir.Constant(start.type, 0)), self._builder.block
        )
        self._builder.branch(cond_block)
        self._builder.position_at_end(exit_block)
        return False

    def _emit_range_trip(self, node, range_type) -> tuple[ir.Value, ir.Value, ir.Value, ir.Value]:
        """Emit the start of a range, its step, whether it has a value, and how many values follow the first.

        Counting the values after the first fits in an unsigned integer even for the full inclusive
        range. LLVM can then see the trip count without testing the direction at each step.
        """
        builder = self._builder
        if node.type == ASTType.RANGE_EXPRESSION:
            start, stop = (self._emit_expression(bound, range_type.element) for bound in node.children)
            if range_type.element == BYTE:
                start, stop = (builder.zext(bound, ir.IntType(32)) for bound in (start, stop))
            down = builder.icmp_signed(">", start, stop, name="range_down")
            step = builder.select(down, ir.Constant(start.type, -1), ir.Constant(start.type, 1), name="range_step")
            distance = builder.select(down, builder.sub(start, stop), builder.sub(stop, start), name="range_distance")
            if range_type.inclusive:
                return start, step, ir.Constant(ir.IntType(1), 1), distance
            zero, one = ir.Constant(start.type, 0), ir.Constant(start.type, 1)
            return start, step, builder.icmp_unsigned("!=", distance, zero), builder.sub(distance, one)
        place = self._enter_source_place(node)  # type: ignore[attr-defined]
        if node.type == ASTType.CALL_EXPRESSION and node.value == "range" and self._is_builtin_call(node.value, node):  # type: ignore[attr-defined]
            start, stop, step = self._emit_range_arguments(node)  # type: ignore[attr-defined]
            inclusive = ir.Constant(ir.IntType(8), 0)
        else:
            pointer = self._emit_expression(node)
            fields = builder.load(pointer, name="range_value")
            start, stop, step, inclusive = (builder.extract_value(fields, index) for index in range(4))
            if not self._junction_expression_is_borrowed(node):  # type: ignore[attr-defined]
                self._release_expression_temporary(pointer, range_type)  # type: ignore[attr-defined]
        self._check_range_step(step)  # type: ignore[attr-defined]
        self._source_place = place
        zero = ir.Constant(step.type, 0)
        up = builder.icmp_signed(">", step, zero, name="range_up")
        low, high = builder.select(up, start, stop), builder.select(up, stop, start)
        # Subtract one before dividing for an exclusive stop. Unsigned arithmetic handles
        # both a distance across zero and a step equal to the most negative integer.
        exclusive = builder.icmp_unsigned("==", inclusive, ir.Constant(inclusive.type, 0), name="range_exclusive")
        entered = builder.select(exclusive, builder.icmp_signed("<", low, high), builder.icmp_signed("<=", low, high))
        distance = builder.sub(builder.sub(high, low), builder.zext(exclusive, step.type), name="range_distance")
        stride = builder.select(up, step, builder.sub(zero, step))
        return start, step, entered, builder.udiv(distance, stride)

    def _emit_for_collection(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        """Lower `for x in list[T]`, `for idx, val in list[T]`, `for key in map[K, V]`, or `for key, value in map[K, V]`."""
        element_type = self._analysis["node_types"].get(id(iterable_node))
        collection_kind = element_type.name.partition("[")[0]
        if collection_kind not in {"list", "set", "map"}:
            raise self._error("Collection iteration requires list, set, or map")
        collection_ptr = self._emit_expression(iterable_node, element_type)
        # The loop owns its collection: it may be a temporary, or a variable that the body reassigns.
        self._forget_expression_temporary(collection_ptr)  # type: ignore[attr-defined]
        if self._junction_expression_is_borrowed(iterable_node):
            self._retain_managed(collection_ptr, element_type)  # type: ignore[attr-defined]
        collection_slot = self._entry_alloca(self._llvm_type(element_type), "for_collection")  # type: ignore[attr-defined]
        self._builder.store(collection_ptr, collection_slot)  # type: ignore[attr-defined]
        self._track_managed_local(collection_slot, element_type)  # type: ignore[attr-defined]
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        index_slot = self._entry_alloca(ir.IntType(64), "for_index")
        self._builder.store(ir.Constant(ir.IntType(64), 0), index_slot)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        self._emit_loop_checks(node)  # type: ignore[attr-defined]
        current_index = self._builder.load(index_slot, name="for_idx")
        length = self._builder.call(length_function(self.module, collection_kind), (collection_ptr,), name="for_len")
        cond = self._builder.icmp_signed("<", current_index, length, name="for_cond")
        self._builder.cbranch(cond, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        if isinstance(element_type, MapType):
            values = self._emit_loop_entry(collection_ptr, current_index, element_type, len(iterators))
        else:
            get_runtime = access_function(self, collection_kind, "get", element_type.element)
            element_slot = self._entry_alloca(
                self._collection_element_llvm_type(element_type.element), "for_elem_storage"
            )
            self._builder.call(get_runtime, (collection_ptr, current_index, self._void_pointer(element_slot)))
            element = self._load_loop_element(element_slot, element_type.element)
            values = [(current_index, INT64), (element, element_type.element)][-len(iterators) :]
        body_snapshot = self._cleanup_snapshot()
        for iterator, (value, kind) in zip(iterators, values, strict=True):
            value_slot = self._entry_alloca(self._llvm_type(kind), iterator.value)
            self._builder.store(value, value_slot)
            self._locals[iterator.value] = value_slot
            self._local_semantic_types[iterator.value] = kind
            self._track_managed_local(value_slot, kind)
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
        incremented = self._builder.add(current_index, ir.Constant(ir.IntType(64), 1), name="for_step_value")
        self._builder.store(incremented, index_slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(exit_block)
        return False

    def _load_loop_element(self, slot, kind):
        element = self._builder.load(slot, name="for_elem")
        return self._builder.trunc(element, ir.IntType(1), name="bool_element") if kind == BOOL else element

    def _emit_loop_entry(self, source, index, kind: MapType, count: int):
        """Read the key of an entry, and its value for a loop with two names; the loop owns what it reads."""
        kinds = (kind.key, kind.value)[:count]
        pointer = ir.IntType(8).as_pointer()
        stored = [self._collection_element_llvm_type(part) for part in kinds]  # type: ignore[attr-defined]
        slots = [self._entry_alloca(part, "for_elem_storage") for part in stored]
        places = [self._void_pointer(slot) for slot in slots]  # type: ignore[attr-defined]
        if count == 1:
            places.append(ir.Constant(pointer, None))
        runtime = self._runtime_function("sigil_map_entry_at", ir.IntType(8), pointer, ir.IntType(64), pointer, pointer)  # type: ignore[attr-defined]
        self._builder.call(runtime, (source, index, *places))
        return [(self._load_loop_element(slot, part), part) for slot, part in zip(slots, kinds, strict=True)]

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
        index_slot = self._entry_alloca(ir.IntType(64), "for_index")
        self._builder.store(ir.Constant(ir.IntType(64), 0), index_slot)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        self._emit_loop_checks(node)  # type: ignore[attr-defined]
        current_index = self._builder.load(index_slot, name="for_idx")
        condition = self._builder.icmp_unsigned("<", current_index, ir.Constant(ir.IntType(64), array_type.length))
        self._builder.cbranch(condition, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        runtime_element_type = self._collection_element_llvm_type(array_type.element)
        element_slot = self._entry_alloca(runtime_element_type, "for_array_element")
        array_runtime = access_function(self, "array", "get", array_type.element, array_type.length)
        found = self._builder.call(
            array_runtime,
            (self._builder.load(array_slot), current_index, self._void_pointer(element_slot)),
        )
        self._trap_on_runtime_failure(found, "array_get")
        element = self._builder.load(element_slot, name="for_elem")
        if array_type.element == BOOL:
            element = self._builder.trunc(element, ir.IntType(1), name="for_bool_elem")
        if len(iterators) == 2:
            idx_slot = self._entry_alloca(ir.IntType(64), iterators[0].value)
            self._builder.store(current_index, idx_slot)
            self._locals[iterators[0].value] = idx_slot
            self._local_semantic_types[iterators[0].value] = INT64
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
        incremented = self._builder.add(current_index, ir.Constant(ir.IntType(64), 1), name="for_step_value")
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

    def _emit_string_next_scalar_inline(self, source, byte_offset_slot, scalar, bytes_pointer, byte_length):
        """Read the next character of the text in the program, when the byte is ASCII.

        The runtime decodes UTF-8, which is a call for every character of the text. Most text is ASCII, so the
        program reads the byte itself and only calls the runtime when the byte is not ASCII or when the text has
        ended, which keeps the error of the runtime the same. The caller passes the bytes and their length of the
        text, which do not change while the loop runs, so it reads them once. A caller never passes a null text:
        the loop body runs only while its scalar length is over zero. `inside` is the fallback that keeps the
        error of the runtime when a text has a scalar length longer than its bytes.
        """
        offset = self._builder.load(byte_offset_slot, name="next_scalar_offset")
        inside = self._builder.icmp_unsigned("<", offset, byte_length, name="next_scalar_inside")
        inside_block = self._builder.function.append_basic_block("string_next_scalar_inside")
        runtime_block = self._builder.function.append_basic_block("string_next_scalar_runtime")
        ascii_block = self._builder.function.append_basic_block("string_next_scalar_ascii")
        done_block = self._builder.function.append_basic_block("string_next_scalar_done")
        self._builder.cbranch(inside, inside_block, runtime_block)
        self._builder.position_at_end(runtime_block)
        self._emit_string_next_scalar(source, byte_offset_slot, scalar)
        self._builder.branch(done_block)
        self._builder.position_at_end(inside_block)
        byte = self._builder.load(
            self._builder.gep(bytes_pointer, (offset,), inbounds=True, name="next_scalar_byte_address"),
            name="next_scalar_byte",
        )
        is_ascii = self._builder.icmp_unsigned("<", byte, ir.Constant(ir.IntType(8), 0x80), name="next_scalar_ascii")
        self._builder.cbranch(is_ascii, ascii_block, runtime_block)
        self._builder.position_at_end(ascii_block)
        self._builder.store(self._builder.zext(byte, ir.IntType(32)), scalar)
        self._builder.store(self._builder.add(offset, ir.Constant(ir.IntType(64), 1)), byte_offset_slot)
        self._builder.branch(done_block)
        self._builder.position_at_end(done_block)

    def _emit_for_string(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        string_value = self._emit_expression(iterable_node, self._analysis["node_types"].get(id(iterable_node)))
        self._forget_expression_temporary(string_value)  # type: ignore[attr-defined]
        if self._junction_expression_is_borrowed(iterable_node):
            self._retain_managed(string_value, STRING)  # type: ignore[attr-defined]
        string_slot = self._entry_alloca(string_value.type, "for_string_source")
        self._builder.store(string_value, string_slot)
        self._track_managed_local(string_slot, STRING)
        self._drain_expression_temporaries()  # type: ignore[attr-defined]
        # The text does not change while the loop runs, so its bytes, their length and its scalar length are read
        # once, before the loop.
        length_runtime = self.module.globals.get("sigil_string_scalar_length") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(64), [ir.IntType(8).as_pointer()]),
            name="sigil_string_scalar_length",
        )
        length = self._builder.call(length_runtime, (string_value,), name="for_len")
        length_slot = self._entry_alloca(ir.IntType(64), "for_string_length")
        self._builder.store(length, length_slot)
        # A null text has no length and never enters the loop, so its fields stay as the entry allocas left
        # them instead of being read.
        bytes_slot = self._entry_alloca(ir.IntType(8).as_pointer(), "for_string_bytes")
        byte_length_slot = self._entry_alloca(ir.IntType(64), "for_string_byte_length")
        present = self._builder.icmp_unsigned(
            "!=", string_value, ir.Constant(string_value.type, None), name="for_text_present"
        )
        fields_block = self._builder.function.append_basic_block("for_string_fields")
        fields_done = self._builder.function.append_basic_block("for_string_fields_done")
        self._builder.cbranch(present, fields_block, fields_done)
        self._builder.position_at_end(fields_block)
        bytes_pointer = self._builder.load(string_field(self._builder, string_value, "bytes"), name="for_bytes")
        self._builder.store(bytes_pointer, bytes_slot)
        byte_length = self._builder.load(
            string_field(self._builder, string_value, "byte_length"), name="for_byte_length"
        )
        self._builder.store(byte_length, byte_length_slot)
        self._builder.branch(fields_done)
        self._builder.position_at_end(fields_done)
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
        length = self._builder.load(length_slot, name="for_len_value")
        cond = self._builder.icmp_signed("<", current_index, length, name="for_cond")
        self._builder.cbranch(cond, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        scalar = self._entry_alloca(ir.IntType(32), "for_scalar")
        self._emit_string_next_scalar_inline(
            string_value,
            byte_offset,
            scalar,
            self._builder.load(bytes_slot, name="next_scalar_bytes"),
            self._builder.load(byte_length_slot, name="next_scalar_length"),
        )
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
        if self._narrows_junction(node):  # type: ignore[attr-defined]
            narrowing = self._junction_narrowing_source(node.children[0].value)  # type: ignore[attr-defined]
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
                    self._bind_junction_branch_view(narrowing, branch, narrowing_source, mask, keep_true=False)  # type: ignore[attr-defined]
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
                self._bind_junction_branch_view(narrowing, branch, narrowing_source, mask, keep_true=True)  # type: ignore[attr-defined]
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
