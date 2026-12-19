"""Function statement lowering mixins."""

from __future__ import annotations

from dataclasses import replace

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    ArrayType,
    ClassType,
    FunctionType,
    INT8,
    INT32,
    IteratorType,
    JunctionType,
    NONE,
    OptionType,
    ResultType,
    UnionType,
)
from src.analyzer.generators import GENERATOR_BODY_RESULT
from src.codegen.statements.generators import ENVIRONMENT
from src.parser.schema import ASTNode, ASTType


class FunctionsCodegenMixin:
    def _main_result_status(self, value, std_error=None):
        """Report an Err on stderr and return the exit status; `std_error` names the std module of an error record."""
        tag = self._builder.extract_value(value, 0, name="main_result_tag")
        is_ok = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1))
        error = self._builder.extract_value(value, 2, name="main_result_error")
        report_block = self._builder.function.append_basic_block("main_result_report")
        status_block = self._builder.function.append_basic_block("main_result_status")
        self._builder.cbranch(is_ok, status_block, report_block)
        self._builder.position_at_end(report_block)
        pointer = ir.IntType(8).as_pointer()
        if std_error is not None:
            name = "sigil_std_error_report"
            arguments = [self._emit_string(std_error)]
            arguments += [self._builder.extract_value(error, index) for index in range(2)]
        else:
            name = "sigil_pipeline_error_report"
            arguments = [self._builder.bitcast(error, pointer, name="main_result_error_pointer")]
        report = self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), [pointer] * len(arguments)), name=name
        )
        self._builder.call(report, arguments)
        self._builder.branch(status_block)
        self._builder.position_at_end(status_block)
        return self._builder.zext(self._builder.xor(is_ok, ir.Constant(ir.IntType(1), 1)), ir.IntType(32))

    def _save_local_scope(self):
        return dict(self._locals), dict(self._local_semantic_types), dict(self._generic_local_slots)

    def _restore_local_scope(self, saved_scope) -> None:
        self._locals, self._local_semantic_types, self._generic_local_slots = saved_scope

    def _emit_function(self, node, signature=None, function_name=None, type_substitutions=None, *, task_body=False):
        """Emit LLVM for a top-level function; `task_body` emits the body that an async function's Task runs."""
        declaration = node.value
        symbol = self._analysis["symbols"].get(declaration.name)
        if not symbol or not isinstance(symbol.type, FunctionType):
            raise self._error(f"Missing signature for function '{declaration.name}'")
        signature = signature or symbol.type
        function_name = function_name or getattr(symbol, "codegen_name", None) or declaration.name
        if declaration.is_async and not task_body:
            self._emit_async_function(node, signature, function_name, type_substitutions)
            return
        function_type = self._callable_function_type(signature)
        function = self.module.globals.get(function_name)
        if not isinstance(function, ir.Function):
            function = ir.Function(self.module, function_type, name=function_name)
        public = function
        element = self._generator_element(node, type_substitutions)  # type: ignore[attr-defined]
        if element is not None:
            function = self._generator_body(public, element)  # type: ignore[attr-defined]
            signature = replace(signature, returns=GENERATOR_BODY_RESULT)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._expression_temporaries = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        self._is_main = False
        self.__dict__["_current_return_type"] = signature.returns
        previous_effect_signature = getattr(self, "_current_effect_signature", None)
        self._current_effect_signature = signature if signature.effects - {"Blocking"} else None
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args[1:], signature.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            value = argument
            if self._type_ops_contains_complex(parameter_type):
                value = self._acquire_value(value, parameter_type)
            self._builder.store(value, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
            if not self._type_ops_contains_complex(parameter_type):
                self._retain_managed(argument, parameter_type)
            self._track_managed_local(slot, parameter_type)
        previous_substitutions = self._type_substitutions
        self._type_substitutions = type_substitutions or {}
        previous_task_body = self._in_task_body
        self._in_task_body = task_body
        try:
            emitted_return = self._emit_function_block(node.children, declaration.name)
        finally:
            self._type_substitutions = previous_substitutions
            self._current_effect_signature = previous_effect_signature
            self._in_task_body = previous_task_body
        if element is not None:
            self._finish_generator(
                public,
                function,
                [ENVIRONMENT, *signature.parameters],
                emitted_return=emitted_return,
                token=node.token,
                function_name=declaration.name,
            )
        elif not emitted_return:
            if signature.returns != NONE:
                raise self._error(f"Function '{declaration.name}' has no supported return")
            self._release_lists()
            if signature.effects - {"Blocking"}:
                self._builder.ret(ir.Constant(self._effect_outcome_type(NONE), None))
            else:
                self._builder.ret_void()

    def _emit_loop_exit(self, kind: str) -> None:
        if not self._loop_targets:
            raise self._error(f"{kind} outside loop")
        target_index = len(self._loop_targets) - 1
        target = self._loop_targets[-1][1 if kind == "break" else 0]
        cleanup_snapshot = self._loop_targets[-1][2]
        active_handler = getattr(self, "_active_try_handler", None)
        # Only a finally between the exit and its target loop runs; a loop inside the try leaves it untouched.
        while active_handler is not None and active_handler.get("terminal_exits") is None:
            active_handler = active_handler.get("enclosing")
        if active_handler is None or target_index >= active_handler.get("loop_depth", 0):
            self._release_superseded_finally_values(loop_depth=target_index)  # type: ignore[attr-defined]
            # The enclosing block drops the tracking: the paths that go on still own these values.
            self._release_tracked_since(cleanup_snapshot)
            self._builder.branch(target)
            return
        resources = self._tracked_resources_since(cleanup_snapshot)
        terminal_block = self._builder.function.append_basic_block(f"try_{kind}_finally")
        enclosing = active_handler.get("enclosing")
        eligible = []
        while enclosing is not None:
            if enclosing.get("terminal_exits") is not None and target_index < enclosing.get("loop_depth", 0):
                eligible.append(enclosing)
            enclosing = enclosing.get("enclosing")
        # The finally that releases superseded values is emitted later, after inner pending values were popped.
        release = (target_index, list(getattr(self, "_pending_finally_values", [])))
        for index, owner in enumerate(reversed(eligible)):
            outer_terminal = self._builder.function.append_basic_block(f"try_{kind}_outer_finally")
            owner["terminal_exits"].append(
                (outer_terminal, target, resources if index == 0 else [], release if index == 0 else None)
            )
            target = outer_terminal
        if eligible:
            active_handler["terminal_exits"].append((terminal_block, target, [], None))
        else:
            active_handler["terminal_exits"].append((terminal_block, target, resources, release))
        self._builder.branch(terminal_block)

    def _release_exit_pending_values(self, loop_depth: int, pending: list) -> None:
        """Release the pending finally values a loop exit superseded, as they stood at the exit."""
        current = getattr(self, "_pending_finally_values", [])
        self._pending_finally_values = pending
        try:
            self._release_superseded_finally_values(loop_depth=loop_depth)  # type: ignore[attr-defined]
        finally:
            self._pending_finally_values = current

    def _emit_function_block(self, statements, function_name: str, is_main: bool = False) -> bool:
        """Emit statements until a terminator is produced."""
        for statement in statements:
            if statement.type == ASTType.FUNCTION_DECLARATION:
                self._emit_local_function_declaration(statement)
            elif statement.type == ASTType.DECORATOR:
                self._emit_local_decorator_declaration(statement)
            elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                self._emit_declaration(statement)
            elif statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                self._emit_destructuring(statement)  # type: ignore[attr-defined]
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                value = self._emit_assignment(statement, discard=True)
                if statement.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, self._analysis["node_types"].get(id(statement)))  # type: ignore[attr-defined]
                elif statement.metadata.get("junction_member_write_result_owned"):
                    self._release_managed(value, self._analysis["node_types"].get(id(statement)))
                elif statement.metadata.get("junction_member_write_plan") and statement.children[1].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(value, self._analysis["node_types"].get(id(statement.children[1])))
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, function_name, is_main):
                    return True
            elif statement.type == ASTType.MATCH_STATEMENT:
                if self._emit_match_statement(statement, function_name, is_main):
                    return True
            elif statement.type == ASTType.TRY_STATEMENT:
                if self._emit_try_statement(statement, function_name, is_main):
                    return True
            elif statement.type == ASTType.RETURN_STATEMENT:
                if self._constructor_inline:
                    self._builder.branch(self._constructor_inline_exit)
                    return True
                current_return_type = getattr(self, "_current_return_type", None)
                generator_return = not statement.children and self._in_generator_body()  # type: ignore[attr-defined]
                if (
                    not statement.children
                    and not is_main
                    and current_return_type != NONE
                    and not self._is_constructor
                    and not generator_return
                ):
                    raise self._error(f"Function '{function_name}' requires a return value")
                if generator_return:
                    value = self._generator_finished()  # type: ignore[attr-defined]
                elif not statement.children and current_return_type == NONE:
                    value = ir.Constant(ir.IntType(32), 0)
                elif (
                    statement.children
                    and statement.children[0].type == ASTType.NONE_LITERAL
                    and (current_return_type == NONE or (is_main and current_return_type is None))
                ):
                    value = ir.Constant(ir.IntType(32), 0)
                else:
                    value = (
                        self._emit_expression(
                            statement.children[0],
                            current_return_type
                            if statement.children[0].type == ASTType.MATCH_EXPRESSION
                            or current_return_type == BOOL
                            or isinstance(current_return_type, (ArrayType, OptionType, ResultType, UnionType))
                            or self._protocol_value_type(current_return_type)
                            else None,
                        )
                        if statement.children
                        else (
                            self._builder.load(self._locals["self"], name="implicit_self")
                            if self._is_constructor
                            else ir.Constant(ir.IntType(32), 0)
                        )
                    )
                retyped = False
                if statement.children:
                    source_type = self._substitute_type(
                        self._node_semantic_type(statement.children[0]), self._type_substitutions
                    )
                    if is_main and current_return_type is None and source_type == NONE:
                        value = ir.Constant(ir.IntType(32), 0)
                    else:
                        target_type = INT32 if is_main and current_return_type is None else current_return_type
                        value = self._widen_scalar(statement.children[0], value, target_type)
                        value = self._upcast_class(value, target_type)  # type: ignore[attr-defined]
                    if (
                        isinstance(source_type, JunctionType)
                        and isinstance(current_return_type, JunctionType)
                        and source_type != current_return_type
                    ):
                        converted = self._emit_junction_retype(value, source_type, current_return_type)
                        if converted is not None:
                            if not self._junction_expression_is_borrowed(statement.children[0]):
                                self._release_expression_temporary(value, source_type)
                            value = converted
                            retyped = True
                if statement.children and self._type_ops_contains_complex(current_return_type):
                    if statement.children[0].metadata.get("owned_typeops_result"):
                        self._forget_expression_temporary(value)
                    else:
                        source = value
                        value = self._acquire_value(value, current_return_type)  # type: ignore[attr-defined]
                        if self._is_raw_typeops_literal(statement.children[0]):
                            self._release_raw_typeops_argument(statement.children[0], source, current_return_type)
                if (
                    statement.children
                    and self._junction_expression_is_borrowed(statement.children[0])
                    and not retyped
                    and not self._type_ops_contains_complex(current_return_type)
                    and not (self._is_constructor and statement.children[0].value == "self")
                ):
                    return_type = getattr(self, "_current_return_type", None)
                    self._retain_managed(value, return_type)
                owned = bool(statement.children and statement.children[0].metadata.get("owned_typeops_result"))
                self._emit_return_exit(value, is_main, owned=owned)
                return True
            elif statement.type == ASTType.CALL_EXPRESSION:
                value = self._emit_expression(statement)
                if statement.value != "super":
                    semantic_type = self._analysis["node_types"].get(id(statement))
                    if statement.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(value, semantic_type)
                    else:
                        self._release_managed(value, semantic_type)
            elif statement.type == ASTType.RESUME_EXPRESSION and getattr(self, "_active_cps_resume", None) is not None:
                value = self._active_cps_resume(statement.children[0])
                self._release_managed(value, self._node_semantic_type(statement))
            elif statement.type in {
                ASTType.UNARY_EXPRESSION,
                ASTType.TERNARY_EXPRESSION,
                ASTType.TRY_EXPRESSION,
                ASTType.AWAIT_EXPRESSION,
                ASTType.HANDLE_EXPRESSION,
                ASTType.COALESCE_EXPRESSION,
                ASTType.SAFE_MEMBER_EXPRESSION,
            }:
                value = self._emit_expression(statement)
                semantic_type = self._analysis["node_types"].get(id(statement))
                if statement.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, semantic_type)
                else:
                    self._release_managed(value, semantic_type)
            elif statement.type == ASTType.CLASS_MEMBER_ACCESS:
                value = self._emit_expression(statement)
                if self._junction_member_expression_owned(statement) or self._member_access_returns_call(statement):
                    semantic_type = self._analysis["node_types"].get(id(statement))
                    if statement.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(value, semantic_type)
                    else:
                        self._release_managed(value, semantic_type)
            elif statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
            elif statement.type == ASTType.YIELD_STATEMENT:
                self._emit_yield(statement, function_name)  # type: ignore[attr-defined]
            elif statement.type == ASTType.YIELD_FROM_STATEMENT:
                if self._emit_yield_from(statement, function_name):  # type: ignore[attr-defined]
                    return True
            elif statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
                self._emit_loop_exit("break" if statement.type == ASTType.BREAK_STATEMENT else "continue")
                return True
            elif statement.type == ASTType.FOR_STATEMENT:
                if self._emit_for(statement, function_name, is_main):
                    return True
            elif statement.type == ASTType.LOOP_STATEMENT:
                self._emit_loop(statement, function_name, is_main)
                if self._builder.block.is_terminated:
                    return True
            elif statement.type in {ASTType.ELLIPSIS_LITERAL}:
                continue
            elif statement.type not in {ASTType.NEWLINE}:
                raise self._error(f"Unsupported statement in function: {statement.type}")
            self._drain_expression_temporaries()
        return False

    def _emit_return_exit(self, value, is_main: bool, *, owned: bool = False) -> None:
        """Return `value`: run the finally blocks due, then release the locals. `owned` drops its tracking."""
        current_return_type = getattr(self, "_current_return_type", None)
        active_handler = getattr(self, "_active_try_handler", None)
        return_handler = active_handler
        while return_handler is not None and return_handler.get("return_finally") is None:
            return_handler = return_handler.get("enclosing")
        if return_handler is not None:
            self._release_superseded_finally_values(return_handler)  # type: ignore[attr-defined]
            return_handler["return_used"] = True
            self._builder.store(value, return_handler["return_slot"])
            if owned:
                self._forget_expression_temporary(value)  # type: ignore[attr-defined]
            self._drain_expression_temporaries()  # type: ignore[attr-defined]
            self._unwind_to_handler(return_handler)  # type: ignore[attr-defined]
            self._builder.branch(return_handler["return_finally"])
            return
        self._release_superseded_finally_values(returning=True)  # type: ignore[attr-defined]
        if owned:
            self._forget_expression_temporary(value)
        self._drain_expression_temporaries()
        self._release_lists()
        if is_main and isinstance(current_return_type, ResultType):
            self._builder.ret(self._main_result_status(value))
        elif current_return_type == NONE:
            if getattr(self, "_current_effect_signature", None) is not None:
                outcome_type = self._effect_outcome_type(NONE)
                if value.type != outcome_type:
                    value = ir.Constant(outcome_type, None)
                self._builder.ret(value)
            else:
                self._builder.ret_void()
        else:
            if getattr(self, "_current_effect_signature", None) is not None:
                outcome_type = self._effect_outcome_type(current_return_type)
                if value.type != outcome_type:
                    outcome = self._builder.insert_value(
                        ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 0), 0
                    )
                    value = self._builder.insert_value(outcome, value, 1)
            self._builder.ret(value)

    def _emit_pending_value_finally(self, statements, function_name, is_main, slot, semantic_type):
        previous = getattr(self, "_pending_finally_values", [])
        if semantic_type is not None and semantic_type != NONE:
            self._pending_finally_values = [
                *previous,
                (slot, semantic_type, getattr(self, "_active_try_handler", None), len(self._loop_targets)),
            ]
        try:
            return self._emit_function_block(statements, function_name, is_main)
        finally:
            self._pending_finally_values = previous

    def _emit_return_finally(self, clause, function_name, is_main, return_slot, current_return_type, enclosing_handler):
        snapshot = self._cleanup_snapshot()
        terminated = self._emit_pending_value_finally(
            clause.children, function_name, is_main, return_slot, current_return_type
        )
        if not terminated and not self._builder.block.is_terminated:
            self._release_tracked_since(snapshot)
            self._discard_tracked_since(snapshot)
            returned = self._builder.load(return_slot, name="try_return_value")
            handler = enclosing_handler
            while handler is not None and handler.get("return_finally") is None:
                handler = handler.get("enclosing")
            if handler is not None:
                self._release_superseded_finally_values(handler)  # type: ignore[attr-defined]
                handler["return_used"] = True
                self._builder.store(returned, handler["return_slot"])
                self._unwind_to_handler(handler)  # type: ignore[attr-defined]
                self._builder.branch(handler["return_finally"])
            else:
                self._release_superseded_finally_values(returning=True)  # type: ignore[attr-defined]
                self._release_lists()
                if is_main and isinstance(current_return_type, ResultType):
                    self._builder.ret(self._main_result_status(returned))
                elif getattr(self, "_current_effect_signature", None) is not None:
                    outcome_type = self._effect_outcome_type(current_return_type)
                    value = ir.Constant(outcome_type, None)
                    if current_return_type != NONE:
                        value = self._builder.insert_value(value, returned, 1)
                    self._builder.ret(value)
                elif current_return_type == NONE:
                    self._builder.ret_void()
                else:
                    self._builder.ret(returned)
        else:
            self._discard_tracked_since(snapshot)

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
            protected_terminated = self._emit_function_block(node.value, function_name, is_main)
        finally:
            self._active_try_handler = previous_handler
        if not protected_terminated and not self._builder.block.is_terminated:
            self._builder.branch(normal_target)
        protected_tracking = self._save_managed_tracking()

        if finally_clause is not None:
            self._builder.position_at_end(normal_target)
            finally_snapshot = self._cleanup_snapshot()
            finally_terminated = self._emit_function_block(finally_clause.children, function_name, is_main)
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
            saved_scope = self._save_local_scope()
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
                caught_terminated = self._emit_function_block(clause.children, function_name, is_main)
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
                    finally_terminated = self._emit_function_block(finally_clause.children, function_name, is_main)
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
                    terminal_finally_terminated = self._emit_function_block(
                        finally_clause.children, function_name, is_main
                    )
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
                    return ClassType("PipelineError")
            pending.extend(reversed([child for child in current.children if hasattr(child, "children")]))
        return None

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
