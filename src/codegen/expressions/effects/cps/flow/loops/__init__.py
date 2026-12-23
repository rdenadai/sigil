"""Loop continuations carrying live locals between iterations."""

from llvmlite import ir

from src.analyzer.types import BOOL, BYTE, INT8, INT32
from src.parser.schema import ASTType

from .collections import SequenceLoopCPSCodegenMixin


class LoopCPSCodegenMixin(SequenceLoopCPSCodegenMixin):
    def _emit_cps_loop(self, loop, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue):
        iterable = loop.children[1]
        element = self._node_semantic_type(iterable).element
        body_statements = loop.children[2:]
        inline_call = False
        if not cleanup:
            iterator = loop.children[0].value
            for statement in body_statements:
                if (
                    statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    and statement.children
                ):
                    if statement.value.name in self._locals or statement.value.name == iterator:
                        inline_call = False
                        break
                    initializer = statement.children[0]
                    if self._handle_computation_is_pure(initializer):
                        continue
                    if (
                        not inline_call
                        and initializer.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}
                        and self._node_semantic_type(statement) == INT32
                        and self._cps_effectful_call(initializer) is not None
                    ):
                        inline_call = True
                        continue
                if (
                    statement.type == ASTType.DESTRUCTURING_DECLARATION
                    and self._handle_computation_is_pure(statement.children[0])
                    and not any(
                        name in self._locals or name == iterator
                        for name in self._pattern_binding_names(statement.children[1])
                    )
                ):
                    continue
                if (
                    statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    and statement.children[0].type == ASTType.IDENTIFIER
                    and statement.children[0].value != iterator
                    and self._node_semantic_type(statement.children[0]) == INT32
                    and self._handle_computation_is_pure(statement.children[1])
                ):
                    continue
                inline_call = False
                break
        integer = ir.IntType(32) if element in {BYTE, INT8} else self._llvm_type(element)
        zero = ir.Constant(integer, 0)
        if iterable.type == ASTType.IDENTIFIER:
            value = self._builder.load(self._emit_expression(iterable))
            start, stop, step = (self._builder.extract_value(value, index) for index in range(3))
            inclusive = self._builder.icmp_unsigned(
                "!=", self._builder.extract_value(value, 3), ir.Constant(ir.IntType(8), 0)
            )
            valid = self._builder.function.append_basic_block("effect_loop_valid_step")
            invalid = self._builder.function.append_basic_block("effect_loop_zero_step")
            self._builder.cbranch(self._builder.icmp_signed("==", step, zero), invalid, valid)
            self._builder.position_at_end(invalid)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()
            self._builder.position_at_end(valid)
        else:
            start, stop = (self._emit_expression(bound, element) for bound in iterable.children)
            if element in {BYTE, INT8}:
                extend = self._builder.zext if element == BYTE else self._builder.sext
                start, stop = extend(start, integer), extend(stop, integer)
            inclusive = ir.Constant(ir.IntType(1), getattr(self._node_semantic_type(iterable), "inclusive", False))
            step = self._builder.select(
                self._builder.icmp_signed(">", start, stop), ir.Constant(integer, -1), ir.Constant(integer, 1)
            )
        names = tuple(self._locals)
        types = {name: self._local_semantic_types[name] for name in names}
        values = tuple(self._builder.load(self._locals[name]) for name in names)
        outcome_type = function.function_type.return_type
        pointer = ir.IntType(8).as_pointer()
        suffix_function = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, *[value.type for value in values])),
            name=f"{function.name}.effect.loop.suffix.{len(self.module.globals)}",
        )
        suffix_function.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options, saved_lists = self._option_locals, self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(suffix_function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals, self._list_locals = [], []
        pending = self._cps_unattached_cleanups
        inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()
        if inherited:
            pending[id(suffix_function.args[0])] = inherited
            self._cps_cleanup_joins.add(suffix_function)
        try:
            for name, semantic_type, value in zip(names, types.values(), suffix_function.args[1:], strict=True):
                slot = self._entry_alloca(value.type, name)
                self._builder.store(value, slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
                self._retain_managed(value, semantic_type)
                self._track_managed_local(slot, semantic_type)
            self._emit_cps_sequence(
                suffix,
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=suffix_function.args[0],
                on_break=on_break,
                on_continue=on_continue,
            )
        finally:
            if inherited:
                pending.pop(id(suffix_function.args[0]), None)
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals, self._list_locals = saved_options, saved_lists
        loop_function = ir.Function(
            self.module,
            ir.FunctionType(
                outcome_type, (integer, integer, integer, ir.IntType(1), pointer, *[value.type for value in values])
            ),
            name=f"{function.name}.effect.loop.{len(self.module.globals)}",
        )
        loop_function.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options = self._option_locals
        saved_lists = self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(loop_function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals = []
        self._list_locals = []
        pending = self._cps_unattached_cleanups
        inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()
        if inherited:
            pending[id(loop_function.args[4])] = inherited
            self._cps_cleanup_joins.add(loop_function)
        try:
            for name, semantic_type, value in zip(names, types.values(), loop_function.args[5:], strict=True):
                slot = self._entry_alloca(value.type, name)
                self._builder.store(value, slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
                self._retain_managed(value, semantic_type)
                self._track_managed_local(slot, semantic_type)
            iterator = loop.children[0].value
            index_slot = self._entry_alloca(integer, iterator)
            self._builder.store(loop_function.args[0], index_slot)
            cursor_name = f"{loop_function.name}.cursor"
            stop_name = f"{loop_function.name}.stop"
            step_name = f"{loop_function.name}.step"
            inclusive_name = f"{loop_function.name}.inclusive"
            loop_slots = {}
            for name, value in (
                (stop_name, loop_function.args[1]),
                (step_name, loop_function.args[2]),
                (inclusive_name, loop_function.args[3]),
            ):
                slot = self._entry_alloca(value.type, name)
                self._builder.store(value, slot)
                loop_slots[name] = slot
                self._locals[name] = slot
                self._local_semantic_types[name] = BOOL if name == inclusive_name else element
            self._locals[cursor_name] = index_slot
            self._local_semantic_types[cursor_name] = INT32 if element in {BYTE, INT8} else element
            carried = dict(self._locals)
            condition_block = loop_function.append_basic_block("effect_loop_condition")
            self._builder.branch(condition_block)
            self._builder.position_at_end(condition_block)
            cursor = self._builder.load(index_slot)
            condition = self._builder.select(
                self._builder.icmp_signed(">", loop_function.args[2], zero),
                self._builder.select(
                    loop_function.args[3],
                    self._builder.icmp_signed("<=", cursor, loop_function.args[1]),
                    self._builder.icmp_signed("<", cursor, loop_function.args[1]),
                ),
                self._builder.select(
                    loop_function.args[3],
                    self._builder.icmp_signed(">=", cursor, loop_function.args[1]),
                    self._builder.icmp_signed(">", cursor, loop_function.args[1]),
                ),
            )
            body = loop_function.append_basic_block("effect_loop_body")
            completed = loop_function.append_basic_block("effect_loop_done")
            self._builder.cbranch(condition, body, completed)
            loop_tracking = self._save_managed_tracking()
            loop_locals = self._locals.copy()
            loop_types = self._local_semantic_types.copy()
            self._builder.position_at_end(completed)
            for name in (stop_name, step_name, inclusive_name, cursor_name):
                del self._locals[name]
                del self._local_semantic_types[name]

            def break_loop(active_parent):
                self._cps_leave_loop_scope(names)
                result = self._builder.call(
                    suffix_function,
                    (
                        self._cps_joined_frame(suffix_function, active_parent),
                        *(self._builder.load(self._locals[name]) for name in names),
                    ),
                )
                self._release_cps_managed_locals()
                self._builder.ret(result)

            break_loop(loop_function.args[4])
            self._builder.position_at_end(body)
            self._restore_managed_tracking(loop_tracking)
            self._locals = loop_locals
            self._local_semantic_types = loop_types
            for name, slot in loop_slots.items():
                self._locals[name] = slot
                self._local_semantic_types[name] = BOOL if name == inclusive_name else element
            if element in {BYTE, INT8}:
                iterator_slot = self._entry_alloca(self._llvm_type(element), iterator)
                self._builder.store(self._builder.trunc(cursor, self._llvm_type(element)), iterator_slot)
                self._locals[iterator] = iterator_slot
            else:
                self._locals[iterator] = index_slot
            self._local_semantic_types[iterator] = element
            iteration_tracking = self._cleanup_snapshot()

            def repeat(active_parent):
                self._cps_leave_loop_scope(carried)
                finished = self._builder.function.append_basic_block("effect_loop_final")
                advance = self._builder.function.append_basic_block("effect_loop_advance")
                self._builder.cbranch(
                    self._builder.and_(
                        self._builder.load(self._locals[inclusive_name]),
                        self._builder.icmp_signed(
                            "==",
                            self._builder.load(self._locals[cursor_name]),
                            self._builder.load(self._locals[stop_name]),
                        ),
                    ),
                    finished,
                    advance,
                )
                self._builder.position_at_end(finished)
                saved_tracking = self._save_managed_tracking()
                saved_names = self._locals.copy()
                saved_types = self._local_semantic_types.copy()
                break_loop(active_parent)
                self._builder.position_at_end(advance)
                self._restore_managed_tracking(saved_tracking)
                self._locals = saved_names
                self._local_semantic_types = saved_types
                step_value = self._builder.load(self._locals[step_name])
                add_name = f"llvm.sadd.with.overflow.i{integer.width}"
                add = self.module.globals.get(add_name) or ir.Function(
                    self.module,
                    ir.FunctionType(ir.LiteralStructType((integer, ir.IntType(1))), (integer, integer)),
                    name=add_name,
                )
                advanced = self._builder.call(add, (self._builder.load(self._locals[cursor_name]), step_value))
                following = self._builder.extract_value(advanced, 0)
                overflow = self._builder.function.append_basic_block("effect_loop_overflow")
                advance = self._builder.function.append_basic_block("effect_loop_next")
                self._builder.cbranch(self._builder.extract_value(advanced, 1), overflow, advance)
                self._builder.position_at_end(overflow)
                saved_tracking = self._save_managed_tracking()
                saved_names = self._locals.copy()
                saved_types = self._local_semantic_types.copy()
                break_loop(active_parent)
                self._builder.position_at_end(advance)
                self._restore_managed_tracking(saved_tracking)
                self._locals = saved_names
                self._local_semantic_types = saved_types
                if self._cps_loop_branch_back(quiet, active_parent, ((cursor_name, following),)):
                    return
                arguments = (
                    following,
                    self._builder.load(self._locals[stop_name]),
                    step_value,
                    self._builder.load(self._locals[inclusive_name]),
                    self._cps_joined_frame(loop_function, active_parent),
                    *(self._builder.load(self._locals[name]) for name in names),
                )
                result = self._builder.call(loop_function, arguments)
                self._release_cps_managed_locals()
                self._builder.ret(result)

            previous_inline_loop = getattr(self, "_cps_inline_loop", None)
            self._cps_inline_loop = loop_function if inline_call else None
            previous, quiet = self._cps_enter_quiet_loop(
                loop_function, condition_block, loop_function.args[4], carried, iteration_tracking
            )
            try:
                self._emit_cps_sequence(
                    body_statements,
                    function,
                    repeat,
                    cleanup=cleanup,
                    parent_frame=loop_function.args[4],
                    on_break=break_loop,
                    on_continue=repeat,
                )
            finally:
                self._cps_inline_loop = previous_inline_loop
                self._cps_quiet_loop = previous
        finally:
            if inherited:
                pending.pop(id(loop_function.args[4]), None)
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals = saved_options
            self._list_locals = saved_lists
        result = self._builder.call(
            loop_function, (start, stop, step, inclusive, parent_frame or ir.Constant(pointer, None), *values)
        )
        self._release_cps_managed_locals()
        self._builder.ret(result)

    def _emit_cps_condition_loop(
        self, loop, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
    ):
        names = tuple(self._locals)
        types = {name: self._local_semantic_types[name] for name in names}
        values = tuple(self._builder.load(self._locals[name]) for name in names)
        pointer = ir.IntType(8).as_pointer()
        outcome_type = function.function_type.return_type
        loop_function = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, *[value.type for value in values])),
            name=f"{function.name}.effect.loop.{len(self.module.globals)}",
        )
        loop_function.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options = self._option_locals
        saved_lists = self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(loop_function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals = []
        self._list_locals = []
        pending = self._cps_unattached_cleanups
        inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()
        if inherited:
            pending[id(loop_function.args[0])] = inherited
            self._cps_cleanup_joins.add(loop_function)
        try:
            for name, semantic_type, value in zip(names, types.values(), loop_function.args[1:], strict=True):
                slot = self._entry_alloca(value.type, name)
                self._builder.store(value, slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
                self._retain_managed(value, semantic_type)
                self._track_managed_local(slot, semantic_type)
            carried = dict(self._locals)
            head = loop_function.append_basic_block("effect_loop_head")
            self._builder.branch(head)
            self._builder.position_at_end(head)
            body = loop_function.append_basic_block("effect_loop_body")
            completed = loop_function.append_basic_block("effect_loop_done")
            if loop.value is None:
                self._builder.branch(body)
            else:
                enclosing_exit = self._cps_error_exit
                self._cps_error_exit = loop_function, cleanup, loop_function.args[0]
                condition = self._emit_expression(loop.value)
                self._drain_expression_temporaries()
                self._cps_error_exit = enclosing_exit
                self._builder.cbranch(condition, body, completed)
            loop_locals = self._locals.copy()
            loop_types = self._local_semantic_types.copy()
            loop_tracking = self._save_managed_tracking()
            self._builder.position_at_end(completed)
            if loop.value is None:
                self._builder.unreachable()
            else:
                self._emit_cps_sequence(
                    suffix,
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=loop_function.args[0],
                    on_break=on_break,
                    on_continue=on_continue,
                )
            self._builder.position_at_end(body)
            self._locals = loop_locals
            self._local_semantic_types = loop_types
            self._restore_managed_tracking(loop_tracking)
            iteration_tracking = self._cleanup_snapshot()

            def repeat(active_parent):
                self._cps_leave_loop_scope(carried)
                if self._cps_loop_branch_back(quiet, active_parent):
                    return
                arguments = (
                    self._cps_joined_frame(loop_function, active_parent),
                    *(self._builder.load(self._locals[name]) for name in names),
                )
                result = self._builder.call(loop_function, arguments)
                self._release_cps_managed_locals()
                self._builder.ret(result)

            def break_loop(active_parent):
                self._cps_leave_loop_scope(names)
                self._emit_cps_sequence(
                    suffix,
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=active_parent,
                    on_break=on_break,
                    on_continue=on_continue,
                )

            previous, quiet = self._cps_enter_quiet_loop(
                loop_function, head, loop_function.args[0], carried, iteration_tracking
            )
            try:
                self._emit_cps_sequence(
                    loop.children,
                    function,
                    repeat,
                    cleanup=cleanup,
                    parent_frame=loop_function.args[0],
                    on_break=break_loop,
                    on_continue=repeat,
                )
            finally:
                self._cps_quiet_loop = previous
        finally:
            if inherited:
                pending.pop(id(loop_function.args[0]), None)
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals = saved_options
            self._list_locals = saved_lists
        result = self._builder.call(loop_function, (parent_frame or ir.Constant(pointer, None), *values))
        self._release_cps_managed_locals()
        self._builder.ret(result)
