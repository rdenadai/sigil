"""Function statement lowering mixins."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import ArrayType, FunctionType, NONE, OptionType, ResultType
from src.parser.schema import ASTType


class FunctionsCodegenMixin:
    def _main_result_status(self, value):
        tag = self._builder.extract_value(value, 0, name="main_result_tag")
        is_ok = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1))
        error = self._builder.extract_value(value, 2, name="main_result_error")
        report = self.module.globals.get("sigil_pipeline_error_report") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
            name="sigil_pipeline_error_report",
        )
        report_block = self._builder.function.append_basic_block("main_result_report")
        status_block = self._builder.function.append_basic_block("main_result_status")
        self._builder.cbranch(is_ok, status_block, report_block)
        self._builder.position_at_end(report_block)
        if error.type != ir.IntType(8).as_pointer():
            error = self._builder.bitcast(error, ir.IntType(8).as_pointer(), name="main_result_error_pointer")
        self._builder.call(report, (error,))
        self._builder.branch(status_block)
        self._builder.position_at_end(status_block)
        return self._builder.zext(self._builder.xor(is_ok, ir.Constant(ir.IntType(1), 1)), ir.IntType(32))

    def _save_local_scope(self):
        return dict(self._locals), dict(self._local_semantic_types), dict(self._generic_local_slots)

    def _restore_local_scope(self, saved_scope) -> None:
        self._locals, self._local_semantic_types, self._generic_local_slots = saved_scope

    def _emit_function(self, node, signature=None, function_name=None, type_substitutions=None):
        """Emit LLVM for a top-level function."""
        declaration = node.value
        symbol = self._analysis["symbols"].get(declaration.name)
        if not symbol or not isinstance(symbol.type, FunctionType):
            raise self._error(f"Missing signature for function '{declaration.name}'")
        signature = signature or symbol.type
        function_name = function_name or declaration.name
        function_type = self._callable_function_type(signature)
        function = self.module.globals.get(function_name)
        if not isinstance(function, ir.Function):
            function = ir.Function(self.module, function_type, name=function_name)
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
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args[1:], signature.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
            self._retain_managed(argument, parameter_type)
            self._track_managed_local(slot, parameter_type)
        previous_substitutions = self._type_substitutions
        self._type_substitutions = type_substitutions or {}
        try:
            emitted_return = self._emit_function_block(node.children, declaration.name)
        finally:
            self._type_substitutions = previous_substitutions
        if not emitted_return:
            raise self._error(f"Function '{declaration.name}' has no supported return")

    def _emit_function_block(self, statements, function_name: str, is_main: bool = False) -> bool:
        """Emit statements until a terminator is produced."""
        for statement in statements:
            if statement.type == ASTType.FUNCTION_DECLARATION:
                self._emit_local_function_declaration(statement)
            elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                self._emit_declaration(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(statement)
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
                if not statement.children and not is_main and current_return_type != NONE and not self._is_constructor:
                    raise self._error(f"Function '{function_name}' requires a return value")
                if not statement.children and current_return_type == NONE:
                    self._release_lists()
                    self._builder.ret_void()
                    return True
                if (
                    statement.children
                    and statement.children[0].type == ASTType.NONE_LITERAL
                    and current_return_type == NONE
                ):
                    self._release_lists()
                    self._builder.ret_void()
                    return True
                value = (
                    self._emit_expression(
                        statement.children[0],
                        current_return_type
                        if statement.children[0].type == ASTType.MATCH_EXPRESSION
                        or isinstance(current_return_type, (ArrayType, OptionType, ResultType))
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
                if (
                    statement.children
                    and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                    and not (self._is_constructor and statement.children[0].value == "self")
                ):
                    return_type = getattr(self, "_current_return_type", None)
                    self._retain_managed(value, return_type)
                active_handler = getattr(self, "_active_try_handler", None)
                if active_handler is not None and active_handler.get("return_finally") is not None:
                    active_handler["return_used"] = True
                    self._builder.store(value, active_handler["return_slot"])
                    self._release_lists()
                    self._builder.branch(active_handler["return_finally"])
                    return True
                self._release_lists()
                if is_main and isinstance(current_return_type, ResultType):
                    self._builder.ret(self._main_result_status(value))
                else:
                    self._builder.ret(value)
                return True
            elif statement.type == ASTType.CALL_EXPRESSION:
                value = self._emit_expression(statement)
                if statement.value != "super":
                    self._release_managed(value, self._analysis["node_types"].get(id(statement)))
            elif statement.type in {ASTType.UNARY_EXPRESSION, ASTType.TERNARY_EXPRESSION, ASTType.TRY_EXPRESSION}:
                value = self._emit_expression(
                    statement,
                    self._current_return_type if is_main and statement.type == ASTType.TRY_EXPRESSION else None,
                )
                self._release_managed(value, self._analysis["node_types"].get(id(statement)))
            elif statement.type == ASTType.CLASS_MEMBER_ACCESS:
                # Field reads borrow the value owned by their receiver.
                self._emit_expression(statement)
            elif statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
            elif statement.type == ASTType.BREAK_STATEMENT:
                if not self._loop_targets:
                    raise self._error("break outside loop")
                cleanup_snapshot = self._loop_targets[-1][2]
                self._release_tracked_since(cleanup_snapshot)
                self._discard_tracked_since(cleanup_snapshot)
                active_handler = getattr(self, "_active_try_handler", None)
                if active_handler is not None and active_handler.get("terminal_exits") is not None:
                    terminal_block = self._builder.function.append_basic_block("try_break_finally")
                    self._builder.branch(terminal_block)
                    active_handler["terminal_exits"].append((terminal_block, self._loop_targets[-1][1]))
                else:
                    self._builder.branch(self._loop_targets[-1][1])
                return True
            elif statement.type == ASTType.CONTINUE_STATEMENT:
                if not self._loop_targets:
                    raise self._error("continue outside loop")
                cleanup_snapshot = self._loop_targets[-1][2]
                self._release_tracked_since(cleanup_snapshot)
                self._discard_tracked_since(cleanup_snapshot)
                active_handler = getattr(self, "_active_try_handler", None)
                if active_handler is not None and active_handler.get("terminal_exits") is not None:
                    terminal_block = self._builder.function.append_basic_block("try_continue_finally")
                    self._builder.branch(terminal_block)
                    active_handler["terminal_exits"].append((terminal_block, self._loop_targets[-1][0]))
                else:
                    self._builder.branch(self._loop_targets[-1][0])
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
        return False

    def _emit_try_statement(self, node, function_name: str, is_main: bool = False) -> bool:
        """Lower a Result handler without a finally clause."""
        error_type = self._try_error_type(node.value)
        catches = [clause for clause in node.children if clause.type == ASTType.CATCH_CLAUSE]
        finally_clause = next(
            (clause for clause in node.children if clause.type == ASTType.FINALLY_CLAUSE),
            None,
        )
        current_return_type = getattr(self, "_current_return_type", None)
        if error_type is None and isinstance(current_return_type, ResultType):
            error_type = current_return_type.error
        if error_type is None and catches:
            raise self._error("try statement requires a Result expression")
        if error_type is None:
            raise self._error("try statement requires a Result return type")
        error_slot = self._builder.alloca(self._llvm_type(error_type), name="try_error_slot")
        dispatch_block = self._builder.function.append_basic_block("try_dispatch")
        merge_block = self._builder.function.append_basic_block("try_merge")
        normal_target = merge_block
        return_finally = None
        return_slot = None
        if finally_clause is not None:
            normal_target = self._builder.function.append_basic_block("try_finally")
            return_finally = self._builder.function.append_basic_block("try_return_finally")
            return_slot = self._builder.alloca(self._llvm_type(current_return_type), name="try_return_slot")
        previous_handler = getattr(self, "_active_try_handler", None)
        handler_state = {
            "dispatch": dispatch_block,
            "error_slot": error_slot,
            "return_finally": return_finally,
            "return_slot": return_slot,
            "return_used": False,
            "terminal_exits": [] if finally_clause is not None else None,
        }
        return_finally_emitted = False
        self._active_try_handler = handler_state
        try:
            protected_terminated = self._emit_function_block(node.value, function_name, is_main)
        finally:
            self._active_try_handler = previous_handler
        if not protected_terminated and not self._builder.block.is_terminated:
            self._builder.branch(normal_target)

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

            for terminal_block, target_block in handler_state["terminal_exits"]:
                self._builder.position_at_end(terminal_block)
                terminal_snapshot = self._cleanup_snapshot()
                terminal_finally_terminated = self._emit_function_block(finally_clause.children, function_name, is_main)
                if not terminal_finally_terminated and not self._builder.block.is_terminated:
                    self._release_tracked_since(terminal_snapshot)
                    self._discard_tracked_since(terminal_snapshot)
                    self._builder.branch(target_block)
                else:
                    self._discard_tracked_since(terminal_snapshot)

            if protected_terminated and handler_state["return_used"]:
                self._builder.position_at_end(return_finally)
                return_snapshot = self._cleanup_snapshot()
                return_finally_terminated = self._emit_function_block(finally_clause.children, function_name, is_main)
                if not return_finally_terminated and not self._builder.block.is_terminated:
                    self._release_tracked_since(return_snapshot)
                    self._discard_tracked_since(return_snapshot)
                    returned = self._builder.load(return_slot, name="try_return_value")
                    self._release_lists()
                    if is_main and isinstance(current_return_type, ResultType):
                        self._builder.ret(self._main_result_status(returned))
                    else:
                        self._builder.ret(returned)
                else:
                    self._discard_tracked_since(return_snapshot)
                return_finally_emitted = True

        self._builder.position_at_end(dispatch_block)
        error_value = self._builder.load(error_slot, name="try_error")
        has_fallthrough = not protected_terminated
        for index, clause in enumerate(catches):
            catch_block = self._builder.function.append_basic_block(f"try_catch_{index}")
            next_block = self._builder.function.append_basic_block(f"try_next_catch_{index}")
            condition = self._emit_catch_pattern(clause.value, error_value, error_type)
            self._builder.cbranch(condition, catch_block, next_block)
            self._builder.position_at_end(catch_block)
            saved_scope = self._save_local_scope()
            snapshot = self._cleanup_snapshot()
            if clause.value is not None and clause.value.type == ASTType.RESULT_PATTERN:
                self._emit_match_bindings(clause.value.children[0], error_value, error_type)
            elif clause.value is not None:
                self._emit_match_bindings(clause.value, error_value, error_type)
            previous_catch_handler = getattr(self, "_active_try_handler", None)
            self._active_try_handler = handler_state
            try:
                caught_terminated = self._emit_function_block(clause.children, function_name, is_main)
            finally:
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

        if finally_clause is not None and handler_state["return_used"] and not return_finally_emitted:
            dispatch_tail = self._builder.block
            self._builder.position_at_end(return_finally)
            return_snapshot = self._cleanup_snapshot()
            return_finally_terminated = self._emit_function_block(finally_clause.children, function_name, is_main)
            if not return_finally_terminated and not self._builder.block.is_terminated:
                self._release_tracked_since(return_snapshot)
                self._discard_tracked_since(return_snapshot)
                returned = self._builder.load(return_slot, name="try_return_value")
                self._release_lists()
                if is_main and isinstance(current_return_type, ResultType):
                    self._builder.ret(self._main_result_status(returned))
                else:
                    self._builder.ret(returned)
            else:
                self._discard_tracked_since(return_snapshot)
            return_finally_emitted = True
            self._builder.position_at_end(dispatch_tail)
        elif finally_clause is not None and not handler_state["return_used"]:
            dispatch_tail = self._builder.block
            self._builder.position_at_end(return_finally)
            self._builder.unreachable()
            self._builder.position_at_end(dispatch_tail)

        if finally_clause is not None:
            error_finally = self._builder.function.append_basic_block("try_finally_error")
            self._builder.branch(error_finally)
            self._builder.position_at_end(error_finally)
            finally_snapshot = self._cleanup_snapshot()
            finally_terminated = self._emit_function_block(finally_clause.children, function_name, is_main)
            if finally_terminated:
                self._discard_tracked_since(finally_snapshot)
                self._builder.position_at_end(merge_block)
                if not has_fallthrough:
                    self._builder.unreachable()
                    return True
                return False
            self._release_tracked_since(finally_snapshot)
            self._discard_tracked_since(finally_snapshot)

        propagated = ir.Constant(self._llvm_type(self._current_return_type), None)
        propagated = self._builder.insert_value(propagated, ir.Constant(ir.IntType(8), 0), 0)
        propagated = self._builder.insert_value(propagated, error_value, 2)
        self._release_lists()
        if is_main and isinstance(self._current_return_type, ResultType):
            self._builder.ret(self._main_result_status(propagated))
        else:
            self._builder.ret(propagated)
        self._builder.position_at_end(merge_block)
        if not has_fallthrough:
            self._builder.unreachable()
            return True
        return False

    def _try_error_type(self, nodes):
        pending = list(nodes)
        while pending:
            current = pending.pop()
            if not hasattr(current, "children"):
                continue
            semantic_type = self._analysis["node_types"].get(id(current))
            if isinstance(semantic_type, ResultType):
                return semantic_type.error
            pending.extend(child for child in current.children if hasattr(child, "children"))
        return None

    def _emit_catch_pattern(self, pattern, value, semantic_type):
        if pattern is None or pattern.type == ASTType.WILDCARD_PATTERN:
            return ir.Constant(ir.IntType(1), 1)
        if pattern.type == ASTType.RESULT_PATTERN:
            if pattern.value == "Ok":
                return ir.Constant(ir.IntType(1), 0)
            return self._emit_match_pattern(pattern.children[0], value, semantic_type)
        return self._emit_match_pattern(pattern, value, semantic_type)
