"""Statement and function lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    ArrayType,
    INT8,
    INT32,
    NONE,
    STRING,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    RecordType,
    MapType,
    OptionType,
    RangeType,
)
from src.parser.schema import ASTType


class StatementCodegenMixin:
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
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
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
                value = (
                    self._emit_expression(
                        statement.children[0],
                        current_return_type
                        if isinstance(current_return_type, (ArrayType, OptionType))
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
                self._release_lists()
                self._builder.ret(value)
                return True
            elif statement.type == ASTType.CALL_EXPRESSION:
                value = self._emit_expression(statement)
                if statement.value != "super":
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
                self._builder.branch(self._loop_targets[-1][1])
                return True
            elif statement.type == ASTType.CONTINUE_STATEMENT:
                if not self._loop_targets:
                    raise self._error("continue outside loop")
                cleanup_snapshot = self._loop_targets[-1][2]
                self._release_tracked_since(cleanup_snapshot)
                self._discard_tracked_since(cleanup_snapshot)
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

    def _emit_for(self, node, function_name: str, is_main: bool = False) -> bool:
        iterators = node.value if isinstance(node.value, list) else []
        iterable_index = len(iterators)
        iterable_node = node.children[iterable_index]
        iterable_type = self._analysis["node_types"].get(id(iterable_node))
        snapshot = self._cleanup_snapshot()
        previous_locals = self._locals.copy()
        previous_semantic_types = self._local_semantic_types.copy()
        if isinstance(iterable_type, RangeType):
            terminated = self._emit_for_range(iterators, iterable_node, node, iterable_index, function_name, is_main)
        elif isinstance(iterable_type, ArrayType):
            terminated = self._emit_for_array(iterators, iterable_node, node, iterable_index)
        elif isinstance(iterable_type, CollectionType):
            terminated = self._emit_for_collection(iterators, iterable_node, node, iterable_index)
        elif iterable_type == STRING:
            terminated = self._emit_for_string(iterators, iterable_node, node, iterable_index)
        else:
            raise self._error(f"for-loop codegen does not support iterable type {iterable_type}")
        self._discard_tracked_since(snapshot)
        self._locals = previous_locals
        self._local_semantic_types = previous_semantic_types
        return terminated

    def _emit_for_range(self, iterators, iterable_node, node, iterable_index, function_name, is_main) -> bool:
        """Lower a `for i in <range>` loop.

        Handles both RANGE_EXPRESSION (the `..` operator, which lacks an
        explicit step) and CALL_EXPRESSION (the `range()` builtin, whose
        call returns a struct of {start, stop, step}).
        """
        iterable_type = self._analysis["node_types"][id(iterable_node)]
        element_type = iterable_type.element
        inclusive = getattr(iterable_type, "inclusive", False)
        if iterable_node.type == ASTType.RANGE_EXPRESSION:
            start = self._emit_expression(iterable_node.children[0], element_type)
            stop = self._emit_expression(iterable_node.children[1], element_type)
        else:
            start = ir.Constant(self._llvm_type(element_type), 0)
            range_struct = self._emit_expression(iterable_node)
            range_struct_value = self._builder.load(range_struct, name="range_value")
            start = self._builder.extract_value(range_struct_value, 0, name="range_start")
            stop = self._builder.extract_value(range_struct_value, 1, name="range_stop")
            step = self._builder.extract_value(range_struct_value, 2, name="range_step")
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
        iterator = iterators[0]
        slot = self._builder.alloca(start.type, name=iterator.value)
        self._builder.store(start, slot)
        self._locals[iterator.value] = slot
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
        current = self._builder.load(slot, name="for_current")
        step_positive = self._builder.icmp_signed(">", step, ir.Constant(step.type, 0), name="step_pos")
        positive_operator = "<=" if inclusive else "<"
        negative_operator = ">=" if inclusive else ">"
        cond_pos = self._builder.icmp_signed(positive_operator, current, stop, name="for_cond_pos")
        cond_neg = self._builder.icmp_signed(negative_operator, current, stop, name="for_cond_neg")
        cond = self._builder.select(step_positive, cond_pos, cond_neg, name="for_cond")
        self._builder.cbranch(cond, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        body_terminated = self._emit_function_block(node.children[iterable_index + 1 :], function_name, is_main)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot)
            self._discard_tracked_since(body_snapshot)
            self._builder.branch(step_block)
        else:
            self._discard_tracked_since(body_snapshot)
        self._builder.position_at_end(step_block)
        current_for_step = self._builder.load(slot, name="for_current")
        overflow_type = ir.LiteralStructType([current_for_step.type, ir.IntType(1)])
        add_name = f"llvm.sadd.with.overflow.i{current_for_step.type.width}"
        add_runtime = self.module.globals.get(add_name) or ir.Function(
            self.module, ir.FunctionType(overflow_type, (current_for_step.type, current_for_step.type)), name=add_name
        )
        stepped = self._builder.call(add_runtime, (current_for_step, step), name="for_step_result")
        incremented = self._builder.extract_value(stepped, 0, name="for_step_value")
        overflowed = self._builder.extract_value(stepped, 1, name="for_step_overflow")
        next_block = self._builder.function.append_basic_block("for_step_next")
        self._builder.cbranch(overflowed, exit_block, next_block)
        self._builder.position_at_end(next_block)
        self._builder.store(incremented, slot)
        self._builder.branch(cond_block)
        self._builder.position_at_end(exit_block)
        return body_terminated and False

    def _emit_for_collection(self, iterators, iterable_node, node, iterable_index) -> bool:
        """Lower `for x in list[T]` or `for idx, val in list[T]`."""
        element_type = self._analysis["node_types"].get(id(iterable_node))
        collection_kind = "set" if element_type.name.startswith("set[") else "list"
        if not element_type.name.startswith(("list[", "set[")):
            raise self._error("Collection iteration requires list or set")
        collection_ptr = self._emit_expression(iterable_node, element_type)
        index_slot = self._builder.alloca(ir.IntType(32), name="for_index")
        self._builder.store(ir.Constant(ir.IntType(32), 0), index_slot)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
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
        get_call_name = f"sigil_{collection_kind}_get"
        element_llvm_type = self._collection_element_llvm_type(element_type.element)
        get_runtime = self.module.globals.get(get_call_name) or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), [ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(8).as_pointer()]),
            name=get_call_name,
        )
        length_for_call = self._builder.sext(current_index, ir.IntType(64), name="for_idx_i64")
        element_slot = self._builder.alloca(element_llvm_type, name="for_elem_storage")
        self._builder.call(get_runtime, (collection_ptr, length_for_call, self._void_pointer(element_slot)))
        element = self._builder.load(element_slot, name="for_elem")
        if element_type.element == BOOL:
            element = self._builder.trunc(element, ir.IntType(1), name="bool_element")
        if len(iterators) == 2:
            idx_slot = self._builder.alloca(ir.IntType(32), name=iterators[0].value)
            self._builder.store(current_index, idx_slot)
            self._locals[iterators[0].value] = idx_slot
            self._local_semantic_types[iterators[0].value] = INT32
            val_slot = self._builder.alloca(self._llvm_type(element_type.element), name=iterators[1].value)
            self._builder.store(element, val_slot)
            self._locals[iterators[1].value] = val_slot
            self._local_semantic_types[iterators[1].value] = element_type.element
        else:
            self._locals[iterators[0].value] = self._builder.alloca(
                self._llvm_type(element_type.element), name=iterators[0].value
            )
            self._builder.store(element, self._locals[iterators[0].value])
            self._local_semantic_types[iterators[0].value] = element_type.element
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        body_terminated = self._emit_function_block(node.children[iterable_index + 1 :], None, is_main=False)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot)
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

    def _emit_loop(self, node, function_name: str, is_main: bool = False) -> bool:
        """Lower a conditional or unconditional loop."""
        body_block = self._builder.function.append_basic_block("loop_body")
        exit_block = self._builder.function.append_basic_block("loop_exit")
        if node.value is None:
            condition_block = body_block
            self._builder.branch(body_block)
        else:
            condition_block = self._builder.function.append_basic_block("loop_cond")
            self._builder.branch(condition_block)
            self._builder.position_at_end(condition_block)
            condition = self._emit_expression(node.value)
            self._builder.cbranch(condition, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        previous_targets = list(self._loop_targets)
        self._loop_targets.append((condition_block, exit_block, body_snapshot))
        try:
            body_terminated = self._emit_function_block(node.children, function_name, is_main)
        finally:
            self._loop_targets.pop()
            self._loop_targets[:] = previous_targets
            self._restore_local_scope(saved_scope)
        if body_terminated:
            self._discard_tracked_since(body_snapshot)
            self._builder.position_at_end(exit_block)
            return False if node.value is not None else True
        self._release_tracked_since(body_snapshot)
        self._discard_tracked_since(body_snapshot)
        self._builder.branch(condition_block)
        self._builder.position_at_end(exit_block)
        return False

    def _emit_for_array(self, iterators, iterable_node, node, iterable_index) -> bool:
        array_type = self._substitute_type(self._analysis["node_types"][id(iterable_node)], self._type_substitutions)
        array_value = self._emit_expression(iterable_node, array_type)
        array_slot = self._builder.alloca(self._llvm_type(array_type), name="for_array")
        self._builder.store(array_value, array_slot)
        index_slot = self._builder.alloca(ir.IntType(32), name="for_index")
        self._builder.store(ir.Constant(ir.IntType(32), 0), index_slot)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        current_index = self._builder.load(index_slot, name="for_idx")
        condition = self._builder.icmp_unsigned("<", current_index, ir.Constant(ir.IntType(32), array_type.length))
        self._builder.cbranch(condition, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        element_ptr = self._builder.gep(array_slot, [ir.Constant(ir.IntType(32), 0), current_index], inbounds=True)
        element = self._builder.load(element_ptr, name="for_elem")
        if len(iterators) == 2:
            idx_slot = self._builder.alloca(ir.IntType(32), name=iterators[0].value)
            self._builder.store(current_index, idx_slot)
            self._locals[iterators[0].value] = idx_slot
            self._local_semantic_types[iterators[0].value] = INT32
            value_name = iterators[1].value
        else:
            value_name = iterators[0].value
        value_slot = self._builder.alloca(self._llvm_type(array_type.element), name=value_name)
        self._builder.store(element, value_slot)
        self._locals[value_name] = value_slot
        self._local_semantic_types[value_name] = array_type.element
        self._retain_managed(element, array_type.element)
        self._track_managed_local(value_slot, array_type.element)
        body_terminated = self._emit_function_block(node.children[iterable_index + 1 :], None, is_main=False)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot)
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

    def _emit_for_string(self, iterators, iterable_node, node, iterable_index) -> bool:
        string_value = self._emit_expression(iterable_node, self._analysis["node_types"].get(id(iterable_node)))
        index_slot = self._builder.alloca(ir.IntType(32), name="for_index")
        self._builder.store(ir.Constant(ir.IntType(32), 0), index_slot)
        cond_block = self._builder.function.append_basic_block("for_cond")
        body_block = self._builder.function.append_basic_block("for_body")
        step_block = self._builder.function.append_basic_block("for_step")
        exit_block = self._builder.function.append_basic_block("for_exit")
        self._builder.branch(cond_block)
        self._builder.position_at_end(cond_block)
        current_index = self._builder.load(index_slot, name="for_idx")
        strlen_runtime = self.module.globals.get("strlen") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(64), [string_value.type]),
            name="strlen",
        )
        length = self._builder.call(strlen_runtime, (string_value,), name="for_len")
        length_trunc = self._builder.trunc(length, ir.IntType(32), name="for_len_trunc")
        cond = self._builder.icmp_signed("<", current_index, length_trunc, name="for_cond")
        self._builder.cbranch(cond, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        self._loop_targets.append((step_block, exit_block, body_snapshot))
        byte_ptr = self._builder.gep(string_value, [current_index], inbounds=True, name="for_byte_ptr")
        byte = self._builder.load(byte_ptr, name="for_byte")
        if len(iterators) == 2:
            idx_slot = self._builder.alloca(ir.IntType(32), name=iterators[0].value)
            self._builder.store(current_index, idx_slot)
            self._locals[iterators[0].value] = idx_slot
            self._local_semantic_types[iterators[0].value] = INT32
            byte_slot = self._builder.alloca(ir.IntType(8), name=iterators[1].value)
            self._builder.store(byte, byte_slot)
            self._locals[iterators[1].value] = byte_slot
            self._local_semantic_types[iterators[1].value] = INT8
        else:
            self._locals[iterators[0].value] = self._builder.alloca(ir.IntType(8), name=iterators[0].value)
            self._builder.store(byte, self._locals[iterators[0].value])
            self._local_semantic_types[iterators[0].value] = self._analysis["node_types"][id(iterable_node)]
        body_terminated = self._emit_function_block(node.children[iterable_index + 1 :], None, is_main=False)
        self._loop_targets.pop()
        self._restore_local_scope(saved_scope)
        if not body_terminated:
            self._release_tracked_since(body_snapshot)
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

    def _emit_loop(self, node, function_name: str, is_main: bool = False) -> bool:
        """Lower a `loop:` or `loop <bool>:` statement.

        The CFG has three blocks: ``loop_cond`` (optional), ``loop_body``,
        and ``loop_exit``. ``break`` and ``continue`` target the nearest
        loop via ``_loop_targets``. The optional condition is re-evaluated
        at the top of every iteration; ``continue`` jumps straight back to
        the condition recheck.

        Returns ``True`` when the body always exits via ``return`` (an
        unconditional loop with a body that guarantees return propagates
        termination to the enclosing function).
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
            condition = self._emit_expression(node.value)
            self._builder.cbranch(condition, body_block, exit_block)
        self._builder.position_at_end(body_block)
        body_snapshot = self._cleanup_snapshot()
        saved_scope = self._save_local_scope()
        previous_targets = list(self._loop_targets)
        self._loop_targets.append((condition_block, exit_block, body_snapshot))
        try:
            body_terminated = self._emit_function_block(node.children, function_name, is_main)
        finally:
            self._loop_targets.pop()
            self._loop_targets[:] = previous_targets
            self._restore_local_scope(saved_scope)
        if body_terminated:
            self._discard_tracked_since(body_snapshot)
            if node.value is None:
                is_reachable = any(
                    block.terminator is not None and exit_block in block.terminator.operands
                    for block in self._builder.function.basic_blocks
                    if block is not exit_block
                )
                if is_reachable:
                    self._builder.position_at_end(exit_block)
                else:
                    self._builder.position_at_end(exit_block)
                    self._builder.unreachable()
                return True
            self._builder.position_at_end(exit_block)
            return False
        self._release_tracked_since(body_snapshot)
        self._discard_tracked_since(body_snapshot)
        self._builder.branch(condition_block)
        self._builder.position_at_end(exit_block)
        return False

    def _element_suffix(self, element_type) -> str:
        from src.analyzer.types import (
            BOOL,
            FLOAT32,
            FLOAT64,
            INT32,
            INT64,
        )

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
        branch_terminations = []
        has_else = False

        for branch in node.children:
            if branch.type == ASTType.ELSE_STATEMENT:
                has_else = True
                snapshot = self._cleanup_snapshot()
                saved_scope = self._save_local_scope()
                terminated = self._emit_function_block(branch.children, function_name, is_main)
                self._restore_local_scope(saved_scope)
                branch_terminations.append(terminated)
                if not terminated:
                    self._release_tracked_since(snapshot)
                    self._builder.branch(merge_block)
                self._discard_tracked_since(snapshot)
                break

            then_block = self._builder.function.append_basic_block("if_then")
            next_block = self._builder.function.append_basic_block("if_next")
            condition = self._emit_expression(branch.value)
            self._builder.cbranch(condition, then_block, next_block)

            self._builder.position_at_end(then_block)
            snapshot = self._cleanup_snapshot()
            saved_scope = self._save_local_scope()
            terminated = self._emit_function_block(branch.children, function_name, is_main)
            self._restore_local_scope(saved_scope)
            branch_terminations.append(terminated)
            if not terminated:
                self._release_tracked_since(snapshot)
                self._builder.branch(merge_block)
            self._discard_tracked_since(snapshot)
            self._builder.position_at_end(next_block)

        if not has_else:
            self._builder.branch(merge_block)
            branch_terminations.append(False)

        if all(branch_terminations):
            self._builder.function.basic_blocks.remove(merge_block)
            return True

        self._builder.position_at_end(merge_block)
        return False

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

    def _release_tracked_since(self, snapshot: tuple[int, int, int, int, int, set[str]]) -> None:
        """Release managed locals tracked after a snapshot."""
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        for slot, semantic_type in self._list_locals[list_count:]:
            self._release_managed(self._builder.load(slot, name="branch_list_to_release"), semantic_type)
        for slot, semantic_type in self._set_locals[set_count:]:
            self._release_managed(self._builder.load(slot, name="branch_set_to_release"), semantic_type)
        for slot, semantic_type in self._map_locals[map_count:]:
            self._release_managed(self._builder.load(slot, name="branch_map_to_release"), semantic_type)
        for slot, semantic_type in self._class_locals[class_count:]:
            self._release_managed(self._builder.load(slot, name="branch_class_to_release"), semantic_type)
        for slot, semantic_type in self._option_locals[option_count:]:
            self._release_managed(self._builder.load(slot, name="branch_option_to_release"), semantic_type)
        for name in set(self._closure_locals) - closure_names:
            self._release_closure_slot(self._closure_locals[name])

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

    def _emit_main(self, node):
        """Emit the program main function."""
        int32 = ir.IntType(32)
        function = ir.Function(self.module, ir.FunctionType(int32, ()), name="main")
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._builder = builder
        self._locals = {}
        self._current_class = None
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        for statement in node.children:
            if statement.type == ASTType.FUNCTION_DECLARATION:
                self._emit_local_function_declaration(statement)
            elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                self._emit_declaration(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(statement)
            elif statement.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
                value = self._emit_expression(statement)
                semantic_type = self._analysis["node_types"].get(id(statement))
                if statement.type != ASTType.CLASS_MEMBER_ACCESS:
                    self._release_managed(value, semantic_type)
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.RETURN_STATEMENT:
                value = statement.children[0] if statement.children else None
                if value is not None:
                    if value.type == ASTType.NONE_LITERAL:
                        self._release_lists()
                        builder.ret(ir.Constant(int32, 0))
                        return
                    emitted = self._emit_expression(value)
                    self._release_lists()
                    builder.ret(emitted)
                    return
            elif statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
            elif statement.type == ASTType.FOR_STATEMENT:
                if self._emit_for(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.LOOP_STATEMENT:
                self._emit_loop(statement, "main", is_main=True)
                if self._builder.block.is_terminated:
                    return
            elif statement.type not in {ASTType.NEWLINE}:
                raise self._error(f"Unsupported statement in main: {statement.type}")
        self._release_lists()
        builder.ret(ir.Constant(int32, 0))

    def _managed_runtime(self, semantic_type, operation: str):
        if isinstance(semantic_type, CollectionType):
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
        elif isinstance(semantic_type, (ClassType, GenericType)):
            name = f"sigil_class_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, FunctionType):
            name = f"sigil_closure_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        else:
            return None
        return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)

    def _retain_managed(self, value, semantic_type) -> None:
        """Retain a managed value when its runtime supports it."""
        if isinstance(semantic_type, ArrayType):
            for index in range(semantic_type.length):
                self._retain_managed(
                    self._builder.extract_value(value, index, name="array_element_to_retain"), semantic_type.element
                )
            return
        if isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            for field_name, field_type in self._record_field_types[layout_name].items():
                self._retain_managed(
                    self._builder.extract_value(value, self._record_fields[layout_name][field_name]), field_type
                )
            return
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "retain")
            if runtime is None:
                return
            present = self._builder.extract_value(value, 0, name="option_present")
            payload = self._builder.extract_value(value, 1, name="option_payload")
            retain_block = self._builder.function.append_basic_block("retain_option")
            continue_block = self._builder.function.append_basic_block("after_retain_option")
            self._builder.cbranch(present, retain_block, continue_block)
            self._builder.position_at_end(retain_block)
            if self._protocol_value_type(semantic_type.inner):
                payload_data = self._builder.extract_value(payload, 0, name="option_protocol_data_to_retain")
                payload_witness = self._builder.bitcast(
                    self._builder.extract_value(payload, 1, name="option_protocol_witness_to_retain"),
                    ir.IntType(8).as_pointer(),
                )
                self._builder.call(runtime, (payload_data, payload_witness))
            elif isinstance(semantic_type.inner, FunctionType):
                payload = self._builder.extract_value(payload, 1, name="option_callable_environment_to_retain")
            elif isinstance(semantic_type.inner, (ClassType, GenericType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return
        runtime = self._managed_runtime(semantic_type, "retain")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = self._builder.extract_value(value, 1, name="closure_environment_to_retain")
            self._builder.call(runtime, (value,))
            return
        if self._protocol_value_type(semantic_type):
            witness = self._builder.bitcast(self._builder.extract_value(value, 1), ir.IntType(8).as_pointer())
            self._builder.call(runtime, (self._builder.extract_value(value, 0), witness))
            return
        if isinstance(semantic_type, (ClassType, GenericType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_retain")
        self._builder.call(runtime, (value,))

    def _release_managed(self, value, semantic_type) -> None:
        """Release a managed value when its runtime supports it."""
        if isinstance(semantic_type, ArrayType):
            for index in range(semantic_type.length):
                self._release_managed(
                    self._builder.extract_value(value, index, name="array_element_to_release"), semantic_type.element
                )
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
            elif isinstance(semantic_type.inner, (ClassType, GenericType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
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
        if isinstance(semantic_type, (ClassType, GenericType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_release")
        self._builder.call(runtime, (value,))

    def _track_managed_local(self, slot, semantic_type) -> None:
        """Track a managed local for cleanup."""
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            self._list_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            self._set_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, MapType):
            self._map_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ClassType):
            self._class_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ArrayType):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            self._option_locals.append((slot, semantic_type))
        elif self._protocol_value_type(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, FunctionType):
            self._closure_locals[str(len(self._closure_locals))] = slot
        elif (
            isinstance(semantic_type, OptionType) and self._managed_runtime(semantic_type.inner, "release") is not None
        ):
            self._option_locals.append((slot, semantic_type))

    def _emit_declaration(self, node):
        """Emit LLVM for a local declaration."""
        declaration = node.value
        declared_type = self._substitute_type(self._analysis["node_types"][id(node)], self._type_substitutions)
        value = self._emit_expression(node.children[0], declared_type)
        if node.children[0].type in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        }:
            self._retain_managed(value, declared_type)
        length = len(node.children[0].children) if node.children[0].type == ASTType.ARRAY_LITERAL else None
        llvm_type = (
            value.type
            if node.children[0].type == ASTType.LAMBDA_EXPRESSION and isinstance(value.type, ir.LiteralStructType)
            else self._llvm_type(declared_type, length=length)
        )
        slot = self._builder.alloca(llvm_type, name=declaration.name)
        self._builder.store(value, slot)
        self._locals[declaration.name] = slot
        self._local_semantic_types[declaration.name] = declared_type
        self._track_managed_local(slot, declared_type)

    def _emit_local_function_declaration(self, node) -> None:
        """Emit and bind a named local function closure."""
        declaration = node.value
        declared_type = self._substitute_type(self._analysis["node_types"][id(node)], self._type_substitutions)
        if declaration.type_parameters:
            specializations = {
                (tuple(call.metadata["resolved_type_arguments"]), call.metadata["specialized_signature"])
                for call in self._nodes(self._ast)
                if call.type in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}
                and call.value == declaration.name
                and call.metadata.get("function_declaration_id") == id(node)
                and "resolved_type_arguments" in call.metadata
                and "specialized_signature" in call.metadata
            }
            for type_arguments, signature in specializations:
                function_name = self._specialized_function_name(f"{declaration.name}.local.{id(node)}", type_arguments)
                value = self._emit_local_function(node, signature=signature, function_name=function_name)
                slot = self._builder.alloca(value.type, name=f"{declaration.name}.local")
                self._builder.store(value, slot)
                resolved_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions) for argument in type_arguments
                )
                self._generic_local_slots[(id(node), resolved_arguments)] = slot
                self._track_managed_local(slot, signature)
            return
        value = self._emit_local_function(node)
        slot = self._builder.alloca(value.type, name=declaration.name)
        self._builder.store(value, slot)
        self._locals[declaration.name] = slot
        self._local_semantic_types[declaration.name] = declared_type
        self._track_managed_local(slot, declared_type)

    def _emit_assignment(self, node):
        """Emit LLVM for an assignment expression."""
        target = node.children[0]
        if target.type == ASTType.CLASS_MEMBER_ACCESS:
            receiver_slot = self._locals.get(str(target.value))
            receiver_type = self._local_semantic_types.get(str(target.value))
            member = target.children[0]
            if receiver_slot is None:
                raise self._error("Cannot lower unresolved class field assignment")
            if self._protocol_value_type(receiver_type):
                protocol_name = self._protocol_global_name(receiver_type)
                field_name = str(member.value)
                field = self._analysis["symbols"][protocol_name].attributes.get(field_name)
                if field is None:
                    raise self._error(f"Unknown protocol field '{field_name}'")
                field_type = field.type
                if isinstance(receiver_type, GenericType):
                    bindings = dict(
                        zip(
                            self._analysis["symbols"][protocol_name].type_parameters,
                            receiver_type.arguments,
                            strict=True,
                        )
                    )
                    bindings.update(dict(receiver_type.associated_bindings))
                    field_type = self._substitute_type(field_type, bindings)
                operator = node.token.value if node.token is not None else "="
                receiver = self._builder.load(receiver_slot, name=str(target.value))
                data = self._builder.extract_value(receiver, 0, name="protocol_data")
                witness = self._builder.extract_value(receiver, 1, name="protocol_witness")
                read_slot = self._protocol_slots[protocol_name][f"{field_name}.read"]
                read_pointer = self._builder.gep(
                    witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), read_slot)]
                )
                read_type = ir.FunctionType(self._llvm_type(field_type), (ir.IntType(8).as_pointer(),))
                read_callee = self._builder.bitcast(self._builder.load(read_pointer), read_type.as_pointer())
                current = self._builder.call(read_callee, (data,), name="protocol_field_read")
                if operator not in {"=", ":="}:
                    right_type = field_type.inner if isinstance(field_type, OptionType) else field_type
                    right = self._emit_expression(node.children[1], right_type)
                    value = self._emit_compound_value(operator, current, right, field_type)
                else:
                    value = self._emit_expression(node.children[1], field_type)
                write_slot = self._protocol_slots[protocol_name][f"{field_name}.write"]
                write_pointer = self._builder.gep(
                    witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), write_slot)]
                )
                write_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), self._llvm_type(field_type)))
                write_callee = self._builder.bitcast(self._builder.load(write_pointer), write_type.as_pointer())
                self._builder.call(write_callee, (data, value), name="protocol_field_write")
                if node.children[1].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                    self._release_managed(value, field_type)
                return value
            if not isinstance(receiver_type, (ClassType, GenericType)):
                raise self._error("Cannot lower unresolved class field assignment")
            layout_name = (
                self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
                if isinstance(receiver_type, GenericType)
                else receiver_type.name
            )
            field_index = self._class_fields.get(layout_name, {}).get(str(member.value))
            if field_index is None:
                raise self._error(f"Unknown lowered field '{member.value}'")
            receiver = self._builder.load(receiver_slot, name=str(target.value))
            field_pointer = self._builder.gep(
                receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 2)], inbounds=True
            )
            field_type = self._class_field_types[layout_name][str(member.value)]
            operator = node.token.value if node.token is not None else "="
            if operator not in {"=", ":="}:
                current = self._builder.load(field_pointer, name="field_value")
                right_type = field_type.inner if isinstance(field_type, OptionType) else field_type
                right = self._emit_expression(node.children[1], right_type)
                value = self._emit_compound_value(operator, current, right, field_type)
            else:
                value = self._emit_expression(node.children[1], field_type)
            self._retain_managed(value, field_type)
            if not self._is_constructor or str(member.value) in self._constructor_initialized_fields:
                self._release_managed(self._builder.load(field_pointer, name="field_to_release"), field_type)
            self._builder.store(value, field_pointer)
            if self._is_constructor:
                self._constructor_initialized_fields.add(str(member.value))
            if node.children[1].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                self._release_managed(value, field_type)
            return value
        if target.type != ASTType.IDENTIFIER:
            raise self._error("Only local identifier assignment is supported in main")
        slot = self._locals.get(str(target.value))
        if slot is None:
            raise self._error(f"Cannot assign unresolved identifier '{target.value}'")
        target_name = str(target.value)
        target_type = self._local_semantic_types[target_name]
        operator = node.token.value if node.token is not None else "="
        if operator not in {"=", ":="}:
            current = self._builder.load(slot, name="current_value")
            right_type = target_type.inner if isinstance(target_type, OptionType) else target_type
            right = self._emit_expression(node.children[1], right_type)
            value = self._emit_compound_value(operator, current, right, target_type)
        else:
            value = self._emit_expression(node.children[1], target_type)
        target_owned = (
            self._managed_runtime(target_type, "release") is not None
            or (isinstance(target_type, OptionType) and self._managed_runtime(target_type.inner, "release") is not None)
            or isinstance(target_type, ArrayType)
            or (
                isinstance(target_type, (RecordType, GenericType))
                and (isinstance(target_type, RecordType) or isinstance(target_type.base, RecordType))
            )
        )
        if node.children[1].type in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        }:
            self._retain_managed(value, target_type)
        if target_owned:
            self._release_managed(self._builder.load(slot, name="value_to_release"), target_type)
        self._builder.store(value, slot)
        return value

    def _emit_compound_value(self, operator, left, right, semantic_type):
        """Emit the result of a compound assignment."""
        if isinstance(semantic_type, OptionType):
            present = self._builder.extract_value(left, 0, name="compound_option_present")
            payload = self._builder.extract_value(left, 1, name="compound_option_payload")
            present_block = self._builder.function.append_basic_block("compound_option_present")
            none_block = self._builder.function.append_basic_block("compound_option_none")
            merge_block = self._builder.function.append_basic_block("compound_option_merge")
            self._builder.cbranch(present, present_block, none_block)

            self._builder.position_at_end(present_block)
            payload_result = self._emit_scalar_compound_value(operator, payload, right, semantic_type.inner)
            present_value = self._builder.insert_value(
                ir.Constant(self._llvm_type(semantic_type), None),
                ir.Constant(ir.IntType(1), 1),
                0,
            )
            present_value = self._builder.insert_value(present_value, payload_result, 1)
            present_exit = self._builder.block
            self._builder.branch(merge_block)

            self._builder.position_at_end(none_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()

            self._builder.position_at_end(merge_block)
            result = self._builder.phi(self._llvm_type(semantic_type), name="compound_option_value")
            result.add_incoming(present_value, present_exit)
            return result
        return self._emit_scalar_compound_value(operator, left, right, semantic_type)

    def _emit_scalar_compound_value(self, operator, left, right, semantic_type):
        """Emit compound arithmetic for an initialized payload."""
        operator = operator[:-1]
        if isinstance(left.type, ir.IntType) and operator in {"+", "-", "*"}:
            return self._checked_integer_operation(operator, left, right)
        if isinstance(left.type, ir.IntType):
            if operator in {"/", "//", "%"}:
                self._guard_nonzero(right)
                return (
                    self._builder.srem(left, right, name="compound_value")
                    if operator == "%"
                    else self._builder.sdiv(left, right, name="compound_value")
                )
            operations = {
                "&": self._builder.and_,
                "|": self._builder.or_,
                "^": self._builder.xor,
                "<<": self._builder.shl,
                ">>": self._builder.ashr,
            }
            operation = operations.get(operator)
            if operation is not None:
                return operation(left, right, name="compound_value")
        operations = {"+": self._builder.fadd, "-": self._builder.fsub, "*": self._builder.fmul}
        if isinstance(left.type, (ir.FloatType, ir.DoubleType)) and operator == "/":
            return self._builder.fdiv(left, right, name="compound_value")
        operation = operations.get(operator)
        if operation is None:
            raise self._error(f"Unsupported compound assignment operator '{operator}'")
        return operation(left, right, name="compound_value")
