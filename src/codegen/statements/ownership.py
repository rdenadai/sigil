"""Managed-value ownership statement lowering mixins."""

from __future__ import annotations

from contextlib import contextmanager

from llvmlite import ir

from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    COMPLEX,
    FunctionType,
    GenericType,
    HandleType,
    MapType,
    OptionType,
    RangeType,
    ResultType,
    STRING,
    SemanticType,
    RecordType,
    TupleType,
    UnionType,
    IteratorType,
)
from src.parser.schema import ASTNode, ASTType
from src.codegen.expressions.lifetimes import KeptValue, release_kept_value
from src.codegen.statements.shared_ownership import SharedOwnershipCodegenMixin, memoized_by_type
from src.codegen.union_typeops import union_inline_index, union_member_inline

# Expressions that a statement evaluates only to drop their value.
DISCARDED_EXPRESSIONS = {
    ASTType.ARRAY_LITERAL,
    ASTType.MATRIX_LITERAL,
    ASTType.AWAIT_EXPRESSION,
    ASTType.BINARY_EXPRESSION,
    ASTType.BOOLEAN_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.CAST_EXPRESSION,
    ASTType.CHAINED_COMPARISON_EXPRESSION,
    ASTType.CHAR_LITERAL,
    ASTType.CLASS_MEMBER_ACCESS,
    ASTType.COALESCE_EXPRESSION,
    ASTType.COMPLEX_LITERAL,
    ASTType.CUSTOM_NUMERIC_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.HANDLE_EXPRESSION,
    ASTType.IDENTIFIER,
    ASTType.INDEX_EXPRESSION,
    ASTType.INTEGER_LITERAL,
    ASTType.JUNCTION_LITERAL,
    ASTType.LAMBDA_EXPRESSION,
    ASTType.LIST_LITERAL,
    ASTType.LOGICAL_EXPRESSION,
    ASTType.MAP_LITERAL,
    ASTType.NONE_LITERAL,
    ASTType.RANGE_EXPRESSION,
    ASTType.RECORD_LITERAL,
    ASTType.SAFE_MEMBER_EXPRESSION,
    ASTType.SET_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.STRING_TEMPLATE,
    ASTType.TERNARY_EXPRESSION,
    ASTType.TYPE_TEST,
    ASTType.TRY_EXPRESSION,
    ASTType.TUPLE_LITERAL,
    ASTType.UNARY_EXPRESSION,
}


class OwnershipCodegenMixin(SharedOwnershipCodegenMixin):
    _handler_scopes: tuple = ()

    def _emit_discarded_expression(self, statement):
        value = self._emit_expression(statement)
        semantic_type = self._analysis["node_types"].get(id(statement))
        if statement.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(value, semantic_type)
        elif not self._junction_expression_is_borrowed(statement):
            self._release_managed(value, semantic_type)

    def _acquire_value(self, value, semantic_type, builder=None, *, track: bool = False):
        """Acquire an owner without snapshotting already-frozen handles."""
        builder = builder or self._builder
        if self._shares_ownership_code(semantic_type):
            result = self._call_ownership(value, semantic_type, "acquire", builder)
        elif isinstance(semantic_type, (OptionType, ResultType)):
            tag = builder.extract_value(value, 0)
            present = (
                tag
                if isinstance(semantic_type, OptionType)
                else builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 1))
            )
            true_block = builder.function.append_basic_block("acquire_present")
            false_block = builder.function.append_basic_block("acquire_absent")
            merge = builder.function.append_basic_block("acquire_merge")
            builder.cbranch(present, true_block, false_block)
            builder.position_at_end(true_block)
            child_type = semantic_type.inner if isinstance(semantic_type, OptionType) else semantic_type.success
            child = self._acquire_value(builder.extract_value(value, 1), child_type, builder)
            true_value = builder.insert_value(value, child, 1)
            true_end = builder.block
            builder.branch(merge)
            builder.position_at_end(false_block)
            false_value = value
            if isinstance(semantic_type, ResultType):
                child = self._acquire_value(builder.extract_value(value, 2), semantic_type.error, builder)
                false_value = builder.insert_value(value, child, 2)
            false_end = builder.block
            builder.branch(merge)
            builder.position_at_end(merge)
            result = builder.phi(value.type, name="acquired_value")
            result.add_incoming(true_value, true_end)
            result.add_incoming(false_value, false_end)
        elif isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            result = value
            for index, element_type in enumerate(semantic_type.elements):
                element = builder.extract_value(result, index)
                result = builder.insert_value(result, self._acquire_value(element, element_type, builder), index)
        elif isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            result = value
            layout = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
            for name, field_type in self._record_field_types[layout].items():  # type: ignore[attr-defined]
                index = self._record_fields[layout][name]  # type: ignore[attr-defined]
                field = builder.extract_value(result, index)
                result = builder.insert_value(result, self._acquire_value(field, field_type, builder), index)
        elif semantic_type == COMPLEX or (
            isinstance(semantic_type, TupleType)
            and semantic_type.variadic
            and self._type_ops_contains_complex(semantic_type)  # type: ignore[attr-defined]
        ):
            result = self._snapshot_typeops_value(value, semantic_type, builder)  # type: ignore[attr-defined]
        elif isinstance(semantic_type, UnionType) and self._type_ops_contains_complex(semantic_type):  # type: ignore[attr-defined]
            slot = (
                self._entry_alloca(value.type, "acquired_union")  # type: ignore[attr-defined]
                if builder is self._builder
                else builder.alloca(value.type, name="acquired_union")
            )
            builder.store(value, slot)
            retain = self._emit_type_ops_callbacks(semantic_type)[1]  # type: ignore[attr-defined]
            builder.call(retain, (builder.bitcast(slot, retain.args[0].type),))
            result = builder.load(slot)
        else:
            self._retain_managed(value, semantic_type, builder)
            result = value
        if track:
            self._track_expression_temporary(result, semantic_type)
        return result

    def _handoff_aggregate_owners(self, node, owners, *, start: int) -> None:
        if not owners:
            getattr(self, "_pending_tuple_owners", {}).pop(id(node), None)
            return
        counts: dict[int, int] = {}
        for owner_node, value, _ in owners:
            counts[id(value)] = counts.get(id(value), 0) + 1
            owner_node.metadata["tuple_transferred"] = True
        tracked = getattr(self, "_expression_temporaries", [])
        remaining = []
        for item in tracked[start:]:
            key = id(item[0])
            if counts.get(key, 0):
                counts[key] -= 1
            else:
                remaining.append(item)
        tracked[start:] = remaining
        pending = getattr(self, "_pending_tuple_owners", {})
        pending[id(node)] = owners
        self._pending_tuple_owners = pending

    def _push_for_scope_snapshot(self, snapshot) -> None:
        self._for_scope_snapshots = [
            *getattr(self, "_for_scope_snapshots", []),
            (self._builder.function, len(self._loop_targets), snapshot),  # type: ignore[attr-defined]
        ]

    def _entry_alloca(self, llvm_type, name: str, *, zero_initialize: bool = True):
        if isinstance(llvm_type, ir.VoidType):
            # None values have no LLVM type; their slots hold the one-byte placeholder.
            llvm_type = ir.IntType(8)
        current_block = self._builder.block
        entry = self._builder.function.entry_basic_block
        builder = ir.IRBuilder(entry)
        if entry.terminator is not None:
            builder.position_before(entry.terminator)
        else:
            builder.position_at_end(entry)
        slot = builder.alloca(llvm_type, name=name)
        if zero_initialize:
            builder.store(ir.Constant(llvm_type, None), slot)
        self._builder.position_at_end(current_block)
        return slot

    def _save_managed_tracking(self):
        return (
            self._list_locals.copy(),
            self._set_locals.copy(),
            self._map_locals.copy(),
            self._class_locals.copy(),
            self._option_locals.copy(),
            self._closure_locals.copy(),
        )

    def _restore_managed_tracking(self, state) -> None:
        (
            self._list_locals,
            self._set_locals,
            self._map_locals,
            self._class_locals,
            self._option_locals,
            self._closure_locals,
        ) = (item.copy() for item in state)

    def _release_active_lambda_parameters(self) -> None:
        for slot, semantic_type in getattr(self, "_active_lambda_parameters", []):
            value = self._builder.load(slot, name="lambda_parameter_to_release")
            if self._type_ops_contains_complex(semantic_type):  # type: ignore[attr-defined]
                self._release_typeops_value(value, semantic_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(value, semantic_type)

    def _dispatch_result_arm(self, value, semantic_type, operation, action: str, builder=None) -> bool:
        if not self._managed_value_needs_traversal(semantic_type):
            return False
        builder = builder or self._builder
        tag = builder.extract_value(value, 0, name=f"result_tag_to_{action}")
        success_value = builder.extract_value(value, 1, name=f"result_success_to_{action}")
        error_value = builder.extract_value(value, 2, name=f"result_error_to_{action}")
        success_block = builder.function.append_basic_block(f"{action}_result_success")
        error_block = builder.function.append_basic_block(f"{action}_result_error")
        merge_block = builder.function.append_basic_block(f"after_{action}_result")
        builder.cbranch(builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), success_block, error_block)
        builder.position_at_end(success_block)
        operation(success_value, semantic_type.success)
        builder.branch(merge_block)
        builder.position_at_end(error_block)
        operation(error_value, semantic_type.error)
        builder.branch(merge_block)
        builder.position_at_end(merge_block)
        return True

    def _track_expression_temporary(self, value: ir.Value, semantic_type: SemanticType) -> None:
        if not hasattr(self, "_expression_temporaries"):
            self._expression_temporaries = []
        self._expression_temporaries.append((value, semantic_type))

    def _forget_expression_temporary(self, value: ir.Value) -> None:
        tracked = getattr(self, "_expression_temporaries", [])
        for index, (tracked_value, _) in enumerate(tracked):
            if tracked_value is value:
                del tracked[index]
                break

    def _release_expression_temporary(self, value: ir.Value, semantic_type: SemanticType) -> None:
        semantic_type = next(
            (
                tracked_type
                for tracked_value, tracked_type in getattr(self, "_expression_temporaries", [])
                if tracked_value is value
            ),
            semantic_type,
        )
        if isinstance(semantic_type, KeptValue):
            release_kept_value(self, value, semantic_type)
        elif self._type_ops_contains_complex(semantic_type):
            self._release_typeops_value(value, semantic_type)
        else:
            self._release_managed(value, semantic_type)
        self._forget_expression_temporary(value)

    def _own_expression_result(self, node: ASTNode, value: ir.Value, semantic_type: SemanticType) -> ir.Value:
        """Return an emitted value with a reference of its own, which the caller must release."""
        self._forget_expression_temporary(value)
        if node.metadata.get("owned_typeops_result"):
            return value
        if self._type_ops_contains_complex(semantic_type):
            # A complex expression lives in this frame or in its operand.
            owned = self._acquire_value(value, semantic_type)
            if self._is_raw_typeops_literal(node):
                self._release_raw_typeops_argument(node, value, semantic_type)
            return owned
        if self._junction_expression_is_borrowed(node):
            self._retain_managed(value, semantic_type)
        return value

    def _release_expression_temporaries(self, temporaries: list[tuple[ir.Value, SemanticType]]) -> None:
        for value, semantic_type in temporaries:
            self._release_expression_temporary(value, semantic_type)

    def _drain_expression_temporaries(self) -> None:
        tracked = getattr(self, "_expression_temporaries", [])
        for value, semantic_type in reversed(tracked.copy()):
            self._release_expression_temporary(value, semantic_type)

    def _cleanup_snapshot(self) -> tuple[int, int, int, int, int, set[str]]:
        """Capture managed-local tracking state."""
        return (
            len(self._list_locals),
            len(self._set_locals),
            len(self._map_locals),
            len(self._class_locals),
            len(self._option_locals),
            set(self._closure_locals),
        )

    @contextmanager
    def _handler_scope(self, snapshot):
        """Emit a branch or a loop body inside the active handler, which its locals do not reach."""
        previous = self._handler_scopes
        handler = getattr(self, "_active_try_handler", None)
        if handler is not None:
            self._handler_scopes = (*previous, (self._builder.function, handler, snapshot))
        try:
            yield
        finally:
            self._handler_scopes = previous

    def _release_branch_locals(self, snapshot) -> None:
        # Inside a handler, a later pass of a loop can fail before it sets these locals again.
        self._release_tracked_since(snapshot, clear=getattr(self, "_active_try_handler", None) is not None)

    def _unwind_to_handler(self, handler, extra_snapshot=None) -> None:
        snapshots = [
            snapshot
            for function, depth, snapshot in getattr(self, "_for_scope_snapshots", [])
            if function is self._builder.function and depth >= handler.get("loop_depth", 0)
        ]
        for function, active, snapshot in self._handler_scopes:
            while active is not None and active is not handler:
                active = active.get("enclosing")
            if active is handler and function is self._builder.function:
                snapshots.append(snapshot)
        snapshots.extend(
            snapshot
            for snapshot in (
                handler.get("catch_snapshot"),
                getattr(self, "_active_match_guard_snapshot", None),
                extra_snapshot,
            )
            if snapshot is not None
        )
        if snapshots:
            combined = (
                *[min(snapshot[index] for snapshot in snapshots) for index in range(5)],
                set.intersection(*(snapshot[5] for snapshot in snapshots)),
            )
            self._release_tracked_since(combined, clear=True)

    def _release_superseded_finally_values(self, handler=None, *, returning: bool = False, loop_depth=None) -> None:
        for slot, semantic_type, boundary, pending_loop_depth in reversed(getattr(self, "_pending_finally_values", [])):
            if loop_depth is not None and loop_depth >= pending_loop_depth:
                continue
            current = boundary
            while current is not None and current is not handler:
                current = current.get("enclosing")
            if not returning and handler is not None and current is not handler:
                continue
            value = self._builder.load(slot, name="superseded_return")
            if self._type_ops_contains_complex(semantic_type):  # type: ignore[attr-defined]
                self._release_typeops_value(value, semantic_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(value, semantic_type)
            self._builder.store(ir.Constant(slot.type.pointee, None), slot)

    def _release_tracked_since(
        self, snapshot: tuple[int, int, int, int, int, set[str]], *, clear: bool = False
    ) -> None:
        """Release managed locals tracked after a snapshot."""
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        for slot, semantic_type in self._list_locals[list_count:]:
            self._release_managed(self._builder.load(slot, name="branch_list_to_release"), semantic_type)
            if clear:
                self._builder.store(ir.Constant(slot.type.pointee, None), slot)
        for slot, semantic_type in self._set_locals[set_count:]:
            self._release_managed(self._builder.load(slot, name="branch_set_to_release"), semantic_type)
            if clear:
                self._builder.store(ir.Constant(slot.type.pointee, None), slot)
        for slot, semantic_type in self._map_locals[map_count:]:
            self._release_managed(self._builder.load(slot, name="branch_map_to_release"), semantic_type)
            if clear:
                self._builder.store(ir.Constant(slot.type.pointee, None), slot)
        for slot, semantic_type in self._class_locals[class_count:]:
            self._release_managed(self._builder.load(slot, name="branch_class_to_release"), semantic_type)
            if clear:
                self._builder.store(ir.Constant(slot.type.pointee, None), slot)
        for slot, semantic_type in self._option_locals[option_count:]:
            self._release_slot(slot, semantic_type, "branch_option_to_release")
            if clear:
                self._builder.store(ir.Constant(slot.type.pointee, None), slot)
        for name in [name for name in self._closure_locals if name not in closure_names]:
            self._release_closure_slot(self._closure_locals[name])
            if clear:
                slot = self._closure_locals[name]
                self._builder.store(ir.Constant(slot.type.pointee, None), slot)

    def _tracked_resources_since(self, snapshot: tuple[int, int, int, int, int, set[str]]):
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        resources = []
        for tracked in (
            self._list_locals[list_count:],
            self._set_locals[set_count:],
            self._map_locals[map_count:],
            self._class_locals[class_count:],
            self._option_locals[option_count:],
        ):
            resources.extend((slot, semantic_type, False) for slot, semantic_type in tracked)
        resources.extend((slot, None, True) for name, slot in self._closure_locals.items() if name not in closure_names)
        return resources

    def _release_saved_resources(self, resources) -> None:
        for slot, semantic_type, is_closure in resources:
            if is_closure:
                self._release_closure_slot(slot)
            else:
                self._release_slot(slot, semantic_type, "terminal_resource_to_release")

    def _track_saved_resources(self, resources) -> None:
        for index, (slot, semantic_type, is_closure) in enumerate(resources):
            if is_closure:
                self._closure_locals[f"terminal.{index}"] = slot
            else:
                self._track_managed_local(slot, semantic_type)

    def _discard_tracked_since(self, snapshot: tuple[int, int, int, int, int, set[str]]) -> None:
        """Discard managed-local tracking added after a snapshot."""
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        del self._list_locals[list_count:]
        del self._set_locals[set_count:]
        del self._map_locals[map_count:]
        del self._class_locals[class_count:]
        del self._option_locals[option_count:]
        for name in set(self._closure_locals) - closure_names:
            del self._closure_locals[name]

    def _managed_runtime(self, semantic_type, operation: str):
        if isinstance(semantic_type, TupleType) and semantic_type.variadic:
            name = f"sigil_tuple_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, IteratorType):
            name = f"sigil_iterator_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, HandleType):
            name = f"{semantic_type.runtime}_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, RangeType):
            name = f"sigil_range_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, ArrayType):
            name = f"sigil_array_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, CollectionType):
            if not semantic_type.name.startswith(("list[", "set[")):
                return None
            kind = "set" if semantic_type.name.startswith("set[") else "list"
            name = f"sigil_{kind}_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, MapType):
            name = f"sigil_map_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif self._protocol_value_type(semantic_type):
            name = f"sigil_protocol_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
        elif isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            return None
        elif isinstance(semantic_type, (ClassType, GenericType)):
            name = f"sigil_class_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, FunctionType):
            name = f"sigil_closure_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif semantic_type == STRING:
            name = f"sigil_string_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        else:
            return None
        return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)

    def _union_member_managed_handle(self, semantic_type) -> bool:
        return (
            semantic_type == STRING
            or isinstance(semantic_type, (MapType, HandleType))
            or isinstance(semantic_type, CollectionType)
            and semantic_type.name.startswith(("list[", "set["))
            or isinstance(semantic_type, TupleType)
            and semantic_type.variadic
            or isinstance(semantic_type, ClassType)
            and semantic_type.name != "PipelineError"
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, ClassType)
        )

    def _union_member_owned(self, semantic_type) -> bool:
        return self._union_member_managed_handle(semantic_type) or (
            semantic_type != COMPLEX
            and union_member_inline(semantic_type)
            and self._managed_value_needs_traversal(semantic_type)
        )

    def _dispatch_union_managed(self, value, semantic_type, operation, builder) -> None:
        if any(self._union_member_owned(member) for member in semantic_type.members):
            builder.call(self._union_managed_helper(semantic_type, operation), (value,))

    def _union_managed_helper(self, semantic_type, operation):
        """Emit one shared function per union and operation, so each cleanup site stays a single call."""
        function = self._new_type_ops_function(
            f".sigil.union.{semantic_type}.{operation}", ir.VoidType(), (self._llvm_type(semantic_type),)
        )
        if function.blocks:
            return function
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        saved = self._builder
        self._builder = builder
        try:
            self._emit_union_managed_chain(function.args[0], semantic_type, operation, builder)
            builder.ret_void()
        finally:
            self._builder = saved
        return function

    def _emit_union_managed_chain(self, value, semantic_type, operation, builder) -> None:
        tag = builder.extract_value(value, 0)
        payload = builder.extract_value(value, 1)
        for index, member in enumerate(semantic_type.members):
            if not self._union_member_owned(member):
                continue
            active = builder.function.append_basic_block(f"union_managed_{operation}")
            done = builder.function.append_basic_block(f"union_managed_{operation}_done")
            matches = builder.icmp_unsigned("==", tag, ir.Constant(tag.type, index))
            builder.cbranch(matches, active, done)
            builder.position_at_end(active)
            if union_member_inline(member):
                child = builder.extract_value(value, union_inline_index(semantic_type, member))
                if operation == "retain":
                    self._retain_managed(child, member, builder)
                else:
                    self._release_managed(child, member)
            else:
                pointer = builder.inttoptr(payload, ir.IntType(8).as_pointer())
                builder.call(self._managed_runtime(member, operation), (pointer,))
            builder.branch(done)
            builder.position_at_end(done)

    def _retain_managed(self, value, semantic_type, builder=None) -> None:
        """Retain a managed value when its runtime supports it."""
        builder = builder or self._builder
        if isinstance(semantic_type, UnionType):
            self._dispatch_union_managed(value, semantic_type, "retain", builder)
            return
        if self._shares_ownership_code(semantic_type):
            self._call_ownership(value, semantic_type, "retain", builder)
            return
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                runtime = self._managed_runtime(semantic_type, "retain")
                builder.call(runtime, (value,))
                return
            for index, element_type in enumerate(semantic_type.elements):
                self._retain_managed(
                    builder.extract_value(value, index, name="tuple_element_to_retain"), element_type, builder
                )
            return
        if isinstance(semantic_type, (IteratorType, HandleType)):
            runtime = self._managed_runtime(semantic_type, "retain")
            builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, ArrayType):
            runtime = self._managed_runtime(semantic_type, "retain")
            builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            for field_name, field_type in self._record_field_types[layout_name].items():
                self._retain_managed(
                    builder.extract_value(value, self._record_fields[layout_name][field_name]), field_type, builder
                )
            return
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "retain")
            if self._managed_value_needs_traversal(semantic_type.inner):
                present = builder.extract_value(value, 0, name="option_present")
                payload = builder.extract_value(value, 1, name="option_payload")
                retain_block = builder.function.append_basic_block("retain_option_payload")
                continue_block = builder.function.append_basic_block("after_retain_option_payload")
                builder.cbranch(present, retain_block, continue_block)
                builder.position_at_end(retain_block)
                self._retain_managed(payload, semantic_type.inner, builder)
                builder.branch(continue_block)
                builder.position_at_end(continue_block)
                return
            if runtime is None:
                return
            present = builder.extract_value(value, 0, name="option_present")
            payload = builder.extract_value(value, 1, name="option_payload")
            retain_block = builder.function.append_basic_block("retain_option")
            continue_block = builder.function.append_basic_block("after_retain_option")
            builder.cbranch(present, retain_block, continue_block)
            builder.position_at_end(retain_block)
            if self._protocol_value_type(semantic_type.inner):
                payload_data = builder.extract_value(payload, 0, name="option_protocol_data_to_retain")
                payload_witness = builder.bitcast(
                    builder.extract_value(payload, 1, name="option_protocol_witness_to_retain"),
                    ir.IntType(8).as_pointer(),
                )
                builder.call(runtime, (payload_data, payload_witness))
            elif isinstance(semantic_type.inner, FunctionType):
                payload = builder.extract_value(payload, 1, name="option_callable_environment_to_retain")
            elif isinstance(semantic_type.inner, (ClassType, GenericType, RangeType)):
                payload = builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                builder.call(runtime, (payload,))
            builder.branch(continue_block)
            builder.position_at_end(continue_block)
            return
        if isinstance(semantic_type, ResultType):
            self._dispatch_result_arm(
                value, semantic_type, lambda child, kind: self._retain_managed(child, kind, builder), "retain", builder
            )
            return
        runtime = self._managed_runtime(semantic_type, "retain")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = builder.extract_value(value, 1, name="closure_environment_to_retain")
            builder.call(runtime, (value,))
            return
        if self._protocol_value_type(semantic_type):
            witness = builder.bitcast(builder.extract_value(value, 1), ir.IntType(8).as_pointer())
            builder.call(runtime, (builder.extract_value(value, 0), witness))
            return
        if isinstance(semantic_type, (ClassType, GenericType, RangeType)):
            value = builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_retain")
        builder.call(runtime, (value,))

    def _release_managed(self, value, semantic_type) -> None:
        """Release a managed value when its runtime supports it."""
        if isinstance(semantic_type, UnionType):
            self._dispatch_union_managed(value, semantic_type, "release", self._builder)
            return
        if self._shares_ownership_code(semantic_type):
            self._call_ownership(value, semantic_type, "release")
            return
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                runtime = self._managed_runtime(semantic_type, "release")
                self._builder.call(runtime, (value,))
                return
            for index, element_type in enumerate(semantic_type.elements):
                self._release_managed(
                    self._builder.extract_value(value, index, name="tuple_element_to_release"), element_type
                )
            return
        if isinstance(semantic_type, (IteratorType, HandleType)):
            runtime = self._managed_runtime(semantic_type, "release")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, ArrayType):
            runtime = self._managed_runtime(semantic_type, "release")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            for field_name, field_type in self._record_field_types[layout_name].items():
                self._release_managed(
                    self._builder.extract_value(value, self._record_fields[layout_name][field_name]), field_type
                )
            return
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "release")
            if self._managed_value_needs_traversal(semantic_type.inner):
                present = self._builder.extract_value(value, 0, name="option_present")
                payload = self._builder.extract_value(value, 1, name="option_payload")
                release_block = self._builder.function.append_basic_block("release_option_payload")
                continue_block = self._builder.function.append_basic_block("after_release_option_payload")
                self._builder.cbranch(present, release_block, continue_block)
                self._builder.position_at_end(release_block)
                self._release_managed(payload, semantic_type.inner)
                self._builder.branch(continue_block)
                self._builder.position_at_end(continue_block)
                return
            if runtime is None:
                return
            present = self._builder.extract_value(value, 0, name="option_present")
            payload = self._builder.extract_value(value, 1, name="option_payload")
            release_block = self._builder.function.append_basic_block("release_option")
            continue_block = self._builder.function.append_basic_block("after_release_option")
            self._builder.cbranch(present, release_block, continue_block)
            self._builder.position_at_end(release_block)
            if self._protocol_value_type(semantic_type.inner):
                payload_data = self._builder.extract_value(payload, 0, name="option_protocol_data_to_release")
                payload_witness = self._builder.bitcast(
                    self._builder.extract_value(payload, 1, name="option_protocol_witness_to_release"),
                    ir.IntType(8).as_pointer(),
                )
                self._builder.call(runtime, (payload_data, payload_witness))
            elif isinstance(semantic_type.inner, FunctionType):
                payload = self._builder.extract_value(payload, 1, name="option_callable_environment_to_release")
            elif isinstance(semantic_type.inner, (ClassType, GenericType, RangeType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return
        if isinstance(semantic_type, ResultType):
            self._dispatch_result_arm(value, semantic_type, self._release_managed, "release")
            return
        runtime = self._managed_runtime(semantic_type, "release")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = self._builder.extract_value(value, 1, name="closure_environment_to_release")
            self._builder.call(runtime, (value,))
            return
        if self._protocol_value_type(semantic_type):
            witness = self._builder.bitcast(self._builder.extract_value(value, 1), ir.IntType(8).as_pointer())
            self._builder.call(runtime, (self._builder.extract_value(value, 0), witness))
            return
        if isinstance(semantic_type, (ClassType, GenericType, RangeType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_release")
        self._builder.call(runtime, (value,))

    @memoized_by_type
    def _managed_value_needs_traversal(self, semantic_type) -> bool:
        if isinstance(semantic_type, UnionType):
            return any(self._union_member_owned(member) for member in semantic_type.members)
        if isinstance(semantic_type, OptionType):
            return self._managed_runtime(
                semantic_type.inner, "release"
            ) is not None or self._managed_value_needs_traversal(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return any(
                self._managed_runtime(variant, "release") is not None or self._managed_value_needs_traversal(variant)
                for variant in (semantic_type.success, semantic_type.error)
            )
        if isinstance(semantic_type, TupleType):
            return any(
                self._managed_runtime(element, "release") is not None or self._managed_value_needs_traversal(element)
                for element in semantic_type.elements
            )
        return isinstance(semantic_type, ArrayType) or (
            isinstance(semantic_type, (RecordType, GenericType))
            and (isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType))
        )

    def _track_managed_local(self, slot, semantic_type) -> None:
        """Track a managed local for cleanup."""
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            self._list_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            self._set_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, MapType):
            self._map_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            return
        elif isinstance(semantic_type, ClassType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            self._class_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ArrayType):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, TupleType) and semantic_type.variadic:
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, (IteratorType, RangeType, HandleType)):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, TupleType) and self._managed_value_needs_traversal(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif self._protocol_value_type(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, FunctionType):
            self._closure_locals[str(len(self._closure_locals))] = slot
        elif semantic_type == STRING:
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, UnionType) and self._managed_value_needs_traversal(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, OptionType) and (
            self._managed_runtime(semantic_type.inner, "release") is not None
            or self._managed_value_needs_traversal(semantic_type.inner)
        ):
            self._option_locals.append((slot, semantic_type))
        elif self._type_ops_contains_complex(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ResultType) and self._managed_value_needs_traversal(semantic_type):
            self._option_locals.append((slot, semantic_type))
