"""`try` blocks with their `catch` and `finally`."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.core_protocols import PIPELINE_ERROR
from src.analyzer.types import INT8, IteratorType, NONE, ResultType
from src.parser.schema import ASTNode, ASTType


class TryStatementCodegenMixin:
    """Lowers the paths of a `try` block, so that `finally` runs on each of them."""

    def _emit_try_block(self, statements, function_name: str, is_main: bool) -> bool:
        """Emit a block of a `try`, whose names and narrowed types end with it."""
        scope = self._save_local_scope()  # type: ignore[attr-defined]
        try:
            return self._emit_function_block(statements, function_name, is_main)
        finally:
            self._restore_local_scope(scope)  # type: ignore[attr-defined]

    def _emit_try_statement(self, node, function_name: str, is_main: bool = False, *, cleanup: bool = False) -> bool:
        """Lower a Result handler without a finally clause."""
        catches = [clause for clause in node.children if clause.type == ASTType.CATCH_CLAUSE]
        finally_clause = next(
            (clause for clause in node.children if clause.type == ASTType.FINALLY_CLAUSE),
            None,
        )
        current_return_type = getattr(self, "_current_return_type", None)
        if isinstance(current_return_type, ResultType):
            error_type = current_return_type.error
        else:
            error_type = self._try_error_type(node.value)
        if error_type is None and catches:
            raise self._error("try statement requires a Result expression")
        if error_type is None:
            error_type = INT8
        error_slot = self._builder.alloca(self._llvm_type(error_type), name="try_error_slot")
        catch_error_slot = self._builder.alloca(self._llvm_type(error_type), name="try_catch_error_slot")
        dispatch_block = self._builder.function.append_basic_block("try_dispatch")
        catch_error_block = self._builder.function.append_basic_block("try_catch_error")
        merge_block = self._builder.function.append_basic_block("try_merge")
        normal_target = merge_block
        return_finally = None
        return_slot = None
        if finally_clause is not None:
            normal_target = self._builder.function.append_basic_block("try_finally")
            return_finally = self._builder.function.append_basic_block("try_return_finally")
            return_slot = self._builder.alloca(
                self._llvm_type(current_return_type)
                if current_return_type is not None and current_return_type != NONE
                else ir.IntType(32),
                name="try_return_slot",
            )
        previous_handler = getattr(self, "_active_try_handler", None)
        enclosing_handler = previous_handler
        handler_state = {
            "dispatch": dispatch_block,
            "error_slot": error_slot,
            "error_type": error_type,
            "catch_error_slot": catch_error_slot,
            "catch_error_block": catch_error_block,
            "return_finally": return_finally,
            "return_slot": return_slot,
            "return_used": False,
            "terminal_exits": [] if finally_clause is not None else None,
            "enclosing": enclosing_handler,
            "loop_depth": len(self._loop_targets),
        }
        return_finally_emitted = False
        self._active_try_handler = handler_state
        try:
            protected_terminated = self._emit_try_block(node.value, function_name, is_main)
        finally:
            self._active_try_handler = previous_handler
        if not protected_terminated and not self._builder.block.is_terminated:
            self._builder.branch(normal_target)
        protected_tracking = self._save_managed_tracking()

        if finally_clause is not None:
            self._builder.position_at_end(normal_target)
            finally_snapshot = self._cleanup_snapshot()
            finally_terminated = self._emit_try_block(finally_clause.children, function_name, is_main)
            if not finally_terminated and not self._builder.block.is_terminated:
                self._release_tracked_since(finally_snapshot)
                self._discard_tracked_since(finally_snapshot)
                self._builder.branch(merge_block)
            else:
                self._discard_tracked_since(finally_snapshot)

            if protected_terminated and handler_state["return_used"]:
                self._builder.position_at_end(return_finally)
                self._emit_return_finally(
                    finally_clause, function_name, is_main, return_slot, current_return_type, enclosing_handler
                )
                return_finally_emitted = True

        self._restore_managed_tracking(protected_tracking)
        self._builder.position_at_end(dispatch_block)
        error_value = self._builder.load(error_slot, name="try_error")
        has_fallthrough = not protected_terminated
        for index, clause in enumerate(catches):
            next_block = self._builder.function.append_basic_block(f"try_next_catch_{index}")
            condition = self._emit_catch_pattern(clause.value, error_value, error_type)
            if isinstance(condition, ir.Constant) and condition.type == ir.IntType(1) and condition.constant == 0:
                self._builder.branch(next_block)
                self._builder.position_at_end(next_block)
                continue
            catch_block = self._builder.function.append_basic_block(f"try_catch_{index}")
            self._builder.cbranch(condition, catch_block, next_block)
            self._builder.position_at_end(catch_block)
            saved_scope = self._save_local_scope()  # type: ignore[attr-defined]
            snapshot = self._cleanup_snapshot()
            if clause.value is not None:
                catch_payload_pattern = self._catch_payload_pattern(clause.value)
                self._emit_match_bindings(catch_payload_pattern, error_value, error_type)
            if self._type_ops_contains_complex(error_type):  # type: ignore[attr-defined]
                self._release_typeops_value(error_value, error_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(error_value, error_type)  # type: ignore[attr-defined]
            previous_catch_handler = getattr(self, "_active_try_handler", None)
            self._active_try_handler = handler_state
            saved_dispatch = handler_state["dispatch"]
            saved_error_slot = handler_state["error_slot"]
            saved_catch_snapshot = handler_state.get("catch_snapshot")
            handler_state["dispatch"] = catch_error_block
            handler_state["error_slot"] = catch_error_slot
            handler_state["catch_snapshot"] = snapshot
            try:
                caught_terminated = self._emit_try_block(clause.children, function_name, is_main)
            finally:
                handler_state["dispatch"] = saved_dispatch
                handler_state["error_slot"] = saved_error_slot
                handler_state["catch_snapshot"] = saved_catch_snapshot
                self._active_try_handler = previous_catch_handler
            if not self._builder.block.is_terminated:
                self._release_tracked_since(snapshot)
            self._discard_tracked_since(snapshot)
            self._restore_local_scope(saved_scope)
            if not caught_terminated and not self._builder.block.is_terminated:
                if finally_clause is None:
                    self._builder.branch(merge_block)
                else:
                    catch_finally = self._builder.function.append_basic_block(f"try_finally_catch_{index}")
                    self._builder.branch(catch_finally)
                    self._builder.position_at_end(catch_finally)
                    finally_snapshot = self._cleanup_snapshot()
                    finally_terminated = self._emit_try_block(finally_clause.children, function_name, is_main)
                    if not finally_terminated and not self._builder.block.is_terminated:
                        self._release_tracked_since(finally_snapshot)
                        self._discard_tracked_since(finally_snapshot)
                        self._builder.branch(merge_block)
                    else:
                        self._discard_tracked_since(finally_snapshot)
                has_fallthrough = True
            self._builder.position_at_end(next_block)

        dispatch_tail = self._builder.block
        if finally_clause is not None:
            self._restore_managed_tracking(protected_tracking)  # type: ignore[attr-defined]
            for terminal_block, target_block, resources, release in handler_state["terminal_exits"]:
                self._builder.position_at_end(terminal_block)
                terminal_tracking = self._save_managed_tracking()
                resource_slots = {id(slot) for slot, _, _ in resources}
                for tracked in (
                    self._list_locals,
                    self._set_locals,
                    self._map_locals,
                    self._class_locals,
                    self._option_locals,
                ):
                    tracked[:] = [(slot, kind) for slot, kind in tracked if id(slot) not in resource_slots]
                self._closure_locals = {
                    name: slot for name, slot in self._closure_locals.items() if id(slot) not in resource_slots
                }
                terminal_snapshot = self._cleanup_snapshot()
                self._track_saved_resources(resources)
                try:
                    terminal_finally_terminated = self._emit_try_block(finally_clause.children, function_name, is_main)
                    if not terminal_finally_terminated and not self._builder.block.is_terminated:
                        if release is not None:
                            self._release_exit_pending_values(*release)
                        self._release_tracked_since(terminal_snapshot)
                        self._discard_tracked_since(terminal_snapshot)
                        self._builder.branch(target_block)
                    else:
                        self._discard_tracked_since(terminal_snapshot)
                finally:
                    self._restore_managed_tracking(terminal_tracking)
            self._builder.position_at_end(dispatch_tail)
            self._restore_managed_tracking(protected_tracking)  # type: ignore[attr-defined]
        self._builder.position_at_end(catch_error_block)
        catch_error = self._builder.load(catch_error_slot, name="try_catch_error_value")
        if finally_clause is not None:
            catch_finally_snapshot = self._cleanup_snapshot()
            previous_handler = getattr(self, "_active_try_handler", None)
            self._active_try_handler = enclosing_handler
            try:
                catch_finally_terminated = self._emit_pending_value_finally(
                    finally_clause.children, function_name, is_main, catch_error_slot, error_type
                )
            finally:
                self._active_try_handler = previous_handler
            if not catch_finally_terminated and not self._builder.block.is_terminated:
                self._release_tracked_since(catch_finally_snapshot)
                self._discard_tracked_since(catch_finally_snapshot)
            else:
                self._discard_tracked_since(catch_finally_snapshot)
        if self._builder.block.is_terminated:
            pass
        elif cleanup:
            self._builder.unreachable()
        elif enclosing_handler is not None and enclosing_handler.get("dispatch") is not None:
            self._release_superseded_finally_values(enclosing_handler)  # type: ignore[attr-defined]
            catch_error = self._coerce_option_payload(
                catch_error, enclosing_handler["error_type"], source_type=error_type
            )
            self._unwind_to_handler(enclosing_handler)  # type: ignore[attr-defined]
            self._builder.store(catch_error, enclosing_handler["error_slot"])
            self._builder.branch(enclosing_handler["dispatch"])
        elif isinstance(self._current_return_type, ResultType):
            self._release_superseded_finally_values()  # type: ignore[attr-defined]
            catch_error = self._coerce_option_payload(
                catch_error, self._current_return_type.error, source_type=error_type
            )
            propagated_catch_error = ir.Constant(self._llvm_type(self._current_return_type), None)
            propagated_catch_error = self._builder.insert_value(
                propagated_catch_error, ir.Constant(ir.IntType(8), 0), 0
            )
            propagated_catch_error = self._builder.insert_value(propagated_catch_error, catch_error, 2)
            self._release_lists()
            if is_main:
                self._builder.ret(self._main_result_status(propagated_catch_error))
            elif getattr(self, "_current_effect_signature", None) is not None:
                outcome = ir.Constant(self._effect_outcome_type(self._current_return_type), None)
                self._builder.ret(self._builder.insert_value(outcome, propagated_catch_error, 1))
            else:
                self._builder.ret(propagated_catch_error)
        else:
            self._builder.unreachable()
        self._builder.position_at_end(dispatch_tail)
        self._restore_managed_tracking(protected_tracking)

        self._restore_managed_tracking(protected_tracking)
        if finally_clause is not None and handler_state["return_used"] and not return_finally_emitted:
            dispatch_tail = self._builder.block
            self._builder.position_at_end(return_finally)
            self._emit_return_finally(
                finally_clause, function_name, is_main, return_slot, current_return_type, enclosing_handler
            )
            return_finally_emitted = True
            self._builder.position_at_end(dispatch_tail)
        elif finally_clause is not None and not handler_state["return_used"]:
            dispatch_tail = self._builder.block
            self._builder.position_at_end(return_finally)
            self._builder.unreachable()
            self._builder.position_at_end(dispatch_tail)

        self._restore_managed_tracking(protected_tracking)
        if finally_clause is not None:
            error_finally = self._builder.function.append_basic_block("try_finally_error")
            self._builder.branch(error_finally)
            self._builder.position_at_end(error_finally)
            self._restore_managed_tracking(protected_tracking)
            finally_snapshot = self._cleanup_snapshot()
            finally_terminated = self._emit_pending_value_finally(
                finally_clause.children, function_name, is_main, error_slot, error_type
            )
            if finally_terminated:
                self._discard_tracked_since(finally_snapshot)
                self._builder.position_at_end(merge_block)
                self._restore_managed_tracking(protected_tracking)
                if not has_fallthrough:
                    self._builder.unreachable()
                    return True
                return False
            self._release_tracked_since(finally_snapshot)
            self._discard_tracked_since(finally_snapshot)

        if enclosing_handler is not None and enclosing_handler.get("dispatch") is not None:
            self._release_superseded_finally_values(enclosing_handler)  # type: ignore[attr-defined]
            self._unwind_to_handler(enclosing_handler)  # type: ignore[attr-defined]
            propagated_error = self._coerce_option_payload(
                error_value, enclosing_handler["error_type"], source_type=error_type
            )
            self._builder.store(propagated_error, enclosing_handler["error_slot"])
            self._builder.branch(enclosing_handler["dispatch"])
            self._builder.position_at_end(merge_block)
            self._restore_managed_tracking(protected_tracking)
            if not has_fallthrough:
                self._builder.unreachable()
                return True
            return False

        if cleanup or not isinstance(self._current_return_type, ResultType):
            if not has_fallthrough:
                self._builder.unreachable()
                self._builder.position_at_end(merge_block)
                self._builder.unreachable()
                return True
            self._builder.branch(merge_block)
            self._builder.position_at_end(merge_block)
            self._restore_managed_tracking(protected_tracking)
            return False

        self._release_superseded_finally_values()  # type: ignore[attr-defined]
        propagated_error = self._coerce_option_payload(
            error_value, self._current_return_type.error, source_type=error_type
        )
        propagated = ir.Constant(self._llvm_type(self._current_return_type), None)
        propagated = self._builder.insert_value(propagated, ir.Constant(ir.IntType(8), 0), 0)
        propagated = self._builder.insert_value(propagated, propagated_error, 2)
        self._release_lists()
        if is_main and isinstance(self._current_return_type, ResultType):
            self._builder.ret(self._main_result_status(propagated))
        elif getattr(self, "_current_effect_signature", None) is not None:
            outcome = ir.Constant(self._effect_outcome_type(self._current_return_type), None)
            self._builder.ret(self._builder.insert_value(outcome, propagated, 1))
        else:
            self._builder.ret(propagated)
        self._builder.position_at_end(merge_block)
        self._restore_managed_tracking(protected_tracking)
        if not has_fallthrough:
            self._builder.unreachable()
            return True
        return False

    def _try_error_type(self, nodes):
        pending = list(reversed(nodes))
        while pending:
            current = pending.pop()
            if not hasattr(current, "children"):
                continue
            if current.type == ASTType.TRY_EXPRESSION and current.children:
                source_type = self._analysis["node_types"].get(id(current.children[0]))
                if isinstance(source_type, ResultType):
                    return source_type.error
            if current.type == ASTType.FOR_STATEMENT:
                iterators = current.value if isinstance(current.value, list) else []
                iterable = current.children[len(iterators)]
                if isinstance(self._analysis["node_types"].get(id(iterable)), IteratorType):
                    return PIPELINE_ERROR
            pending.extend(reversed([child for child in current.children if hasattr(child, "children")]))
        return None

    def _emit_pipeline_error(self, iterator):
        """Return the error that ended an iterator, for the caller to own."""
        pointer = ir.IntType(8).as_pointer()
        slot = self._entry_alloca(self._llvm_type(PIPELINE_ERROR), "iterator_error_slot")
        runtime = self._runtime_function("sigil_pipeline_error", ir.VoidType(), pointer, pointer)
        self._builder.call(runtime, (iterator, self._builder.bitcast(slot, pointer)))
        return self._builder.load(slot, name="iterator_error")

    def _emit_catch_pattern(self, pattern, value, semantic_type):
        if pattern is None or pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER}:
            return ir.Constant(ir.IntType(1), 1)
        if pattern.type == ASTType.BINDING_PATTERN:
            return self._emit_catch_pattern(pattern.children[0], value, semantic_type)
        if pattern.type == ASTType.RESULT_PATTERN:
            if pattern.value == "Ok":
                return ir.Constant(ir.IntType(1), 0)
            return self._emit_catch_pattern(pattern.children[0], value, semantic_type)
        if pattern.type == ASTType.OR_PATTERN:
            result = ir.Constant(ir.IntType(1), 0)
            for alternative in pattern.children:
                result = self._builder.or_(result, self._emit_catch_pattern(alternative, value, semantic_type))
            return result
        return self._emit_match_pattern(pattern, value, semantic_type)

    def _catch_payload_pattern(self, pattern: ASTNode | None) -> ASTNode:
        if pattern is None:
            return ASTNode(type=ASTType.WILDCARD_PATTERN)
        if pattern.type == ASTType.RESULT_PATTERN:
            if pattern.value == "Ok":
                return ASTNode(type=ASTType.WILDCARD_PATTERN, token=pattern.token)
            return self._catch_payload_pattern(pattern.children[0])
        if pattern.type in {ASTType.OR_PATTERN, ASTType.BINDING_PATTERN}:
            return ASTNode(
                type=pattern.type,
                value=pattern.value,
                children=[self._catch_payload_pattern(child) for child in pattern.children],
                token=pattern.token,
            )
        return pattern
