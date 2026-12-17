"""Lower iterable handler clause loops while preserving their cursors."""

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    IteratorType,
    RangeType,
)
from src.parser.schema import ASTType

from .body import ClauseLoopBodyCPSCodegenMixin


class ClauseIterableLoopCPSCodegenMixin(ClauseLoopBodyCPSCodegenMixin):
    def _emit_cps_clause_loop_stage(
        self,
        statement,
        suffix,
        runner,
        request,
        layouts,
        *,
        owns_request,
        handler_environment,
        managed_names,
        owned_names,
    ):
        iterable = statement.children[len(statement.value)]
        iterable_type = self._node_semantic_type(iterable)
        string = iterable_type == STRING
        element_type = CHAR if string else iterable_type.element
        collection = isinstance(iterable_type, CollectionType)
        array = isinstance(iterable_type, ArrayType)
        iterator_loop = isinstance(iterable_type, IteratorType)
        loop_body = statement.children[len(statement.value) + 1 :]
        if element_type not in {BOOL, BYTE, INT8, INT32, INT64, CHAR, STRING}:
            raise self._error("Continuation lowering requires a scalar iterator in a handler clause")
        integer = ir.IntType(64) if string or iterator_loop or element_type == INT64 else ir.IntType(32)
        pointer = ir.IntType(8).as_pointer()
        inclusive_key = None
        if collection or array or string or iterator_loop:
            start = stop = ir.Constant(integer, 0)
            step = ir.Constant(integer, 1)
        elif iterable.type == ASTType.RANGE_EXPRESSION:
            start = self._emit_expression(iterable.children[0], element_type)
            stop = self._emit_expression(iterable.children[1], element_type)
            if element_type in {BYTE, INT8}:
                extend = self._builder.zext if element_type == BYTE else self._builder.sext
                start, stop = extend(start, integer), extend(stop, integer)
            descending = self._builder.icmp_signed(">", start, stop)
            step = self._builder.select(descending, ir.Constant(integer, -1), ir.Constant(integer, 1))
            inclusive = ir.Constant(ir.IntType(1), iterable_type.inclusive)
        else:
            range_pointer = self._emit_expression(iterable)
            range_value = self._builder.load(range_pointer)
            start, stop, step = (self._builder.extract_value(range_value, index) for index in range(3))
            inclusive = self._builder.icmp_unsigned(
                "!=", self._builder.extract_value(range_value, 3), ir.Constant(ir.IntType(8), 0)
            )
            if iterable.type == ASTType.CALL_EXPRESSION:
                self._release_managed(range_pointer, iterable_type)
        if isinstance(iterable_type, RangeType):
            inclusive_key = f".sigil.effect.range.inclusive.{len(self.module.globals)}"
            inclusive_slot = self._entry_alloca(ir.IntType(1), inclusive_key)
            self._builder.store(inclusive, inclusive_slot)
            self._locals[inclusive_key] = inclusive_slot
            self._local_semantic_types[inclusive_key] = BOOL
        if string:
            source_key = f".sigil.effect.string.source.{len(self.module.globals)}"
            source = self._builder.load(self._locals[iterable.value])
            source_slot = self._entry_alloca(pointer, source_key)
            self._builder.store(source, source_slot)
            self._locals[source_key] = source_slot
            self._local_semantic_types[source_key] = STRING
            managed_names = managed_names | {source_key}
            self._retain_managed(source, STRING)
        captures = [
            (name, self._builder.load(slot), kind)
            for name, slot in self._locals.items()
            if (kind := self._local_semantic_types.get(name)) is not None
        ]
        share_suffix = (
            isinstance(iterable_type, RangeType)
            and bool(loop_body)
            and loop_body[0].type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and loop_body[0].value.name not in self._locals
            and bool(loop_body[0].children)
            and loop_body[0].children[0].type == ASTType.PERFORM_EXPRESSION
            and self._node_semantic_type(loop_body[0]) == INT32
            and all(
                child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                or child.type == ASTType.CALL_EXPRESSION
                and self._node_semantic_type(child) == NONE
                and self._handle_computation_is_pure(child)
                or child.type == ASTType.ASSIGNMENT_EXPRESSION
                and child.children[0].type == ASTType.IDENTIFIER
                and child.children[0].value in self._locals
                and self._node_semantic_type(child.children[0]) == INT32
                and self._handle_computation_is_pure(child.children[1])
                for child in loop_body[1:]
            )
            and getattr(self, "_cps_shared_handler", None) is None
            and all(
                kind in {NONE, STRING}
                or self._cps_scalar_type(kind)
                or isinstance(kind, RangeType)
                or isinstance(kind, CollectionType)
                and kind.name.startswith("list[")
                for _, _, kind in captures
            )
            and not any(item.value in self._locals for item in statement.value)
            and bool(suffix)
            and all(
                child.type in {ASTType.FOR_STATEMENT, ASTType.RETURN_STATEMENT}
                or child.type == ASTType.CALL_EXPRESSION
                and self._node_semantic_type(child) == NONE
                and self._handle_computation_is_pure(child)
                or child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and self._node_semantic_type(child) == INT32
                and self._handle_computation_is_pure(child.children[0])
                for child in suffix
            )
        )
        suffix_function = None
        if share_suffix:
            suffix_function = ir.Function(
                self.module,
                ir.FunctionType(
                    runner.function_type.return_type, (pointer, pointer, *(v.type for _, v, _ in captures))
                ),
                name=f".sigil.effect.clause.loop.suffix.{len(self.module.globals)}",
            )
            suffix_function.linkage = "private"
            saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
            saved_options, saved_lists = self._option_locals, self._list_locals
            saved_scope = self._cps_enter_runtime_scope()
            try:
                self._builder = ir.IRBuilder(suffix_function.append_basic_block("entry"))
                self._locals, self._local_semantic_types = {}, {}
                self._option_locals, self._list_locals = [], []
                for (capture, _, kind), value in zip(captures, suffix_function.args[2:], strict=True):
                    slot = self._entry_alloca(value.type, capture)
                    self._builder.store(value, slot)
                    self._locals[capture] = slot
                    self._local_semantic_types[capture] = kind
                result = self._emit_cps_clause_stage(
                    suffix,
                    runner,
                    suffix_function.args[0],
                    layouts,
                    owns_request=False,
                    handler_environment=suffix_function.args[1] if handler_environment is not None else None,
                    managed_names=managed_names | owned_names,
                )
                self._builder.ret(result)
            finally:
                self._cps_leave_runtime_scope(saved_scope)
                self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
                self._option_locals, self._list_locals = saved_options, saved_lists

        def finish_shared_suffix(current_request, current_environment, current_owned):
            result = self._builder.call(
                suffix_function,
                (
                    current_request,
                    current_environment,
                    *(self._builder.load(self._locals[capture]) for capture, _, _ in captures),
                ),
            )
            for local in current_owned:
                kind = self._local_semantic_types[local]
                self._cps_clause_release(self._builder.load(self._locals[local]), kind)
            return result

        shared_names = self._cps_shared_capture_names()
        resume_positions = [
            index for index, child in enumerate(loop_body) if self._cps_clause_loop_resume(child) is not None
        ]
        nested_resume = any(self._cps_clause_nested_resume(child) for child in loop_body)
        iterative = (
            (
                isinstance(iterable_type, RangeType)
                or (collection or array or iterator_loop)
                and element_type in {BOOL, INT32, INT64, STRING}
                or string
            )
            and (bool(resume_positions) or nested_resume)
            and all(
                self._cps_clause_iterative_statement_supported(
                    child, shared_names, allow_control=True, allow_nested_resume=nested_resume
                )
                for child in loop_body
            )
        )
        if nested_resume and not iterative:
            raise self._error("Continuation lowering requires an iterative conditional resume loop")
        name = f".sigil.effect.clause.loop.{len(self.module.globals)}"
        function_type = ir.FunctionType(
            runner.function_type.return_type,
            (pointer, pointer, *(value.type for _, value, _ in captures), integer, integer, integer),
        )
        owned = ir.Function(self.module, function_type, name=f"{name}.owned")
        borrowed = ir.Function(self.module, function_type, name=f"{name}.borrowed")
        owned.linkage = borrowed.linkage = "private"
        request_key, environment_key = f"{name}.request", f"{name}.environment"
        # Strings use the otherwise unused limit field for the byte offset.
        limit_key = f"{name}.byte_offset" if string else f"{name}.limit"
        direction_key, cursor_key = f"{name}.direction", f"{name}.cursor"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_shared_handler = getattr(self, "_cps_shared_handler", None)
        saved_scope = self._cps_enter_runtime_scope()
        try:
            for function, owns_frame in ((owned, True), (borrowed, False)):
                self._cps_shared_handler = saved_shared_handler
                stage_managed = managed_names if owns_frame else managed_names | owned_names
                stage_owned = owned_names if owns_frame else frozenset()
                body_owned = stage_owned | (
                    frozenset({statement.value[-1].value}) if self._cps_owned_value_type(element_type) else frozenset()
                )
                self._builder = ir.IRBuilder(function.append_basic_block("entry"))
                self._locals, self._local_semantic_types = {}, {}
                for offset, (capture, _, kind) in enumerate(captures, start=2):
                    slot = self._entry_alloca(function.args[offset].type, capture)
                    self._builder.store(function.args[offset], slot)
                    self._locals[capture] = slot
                    self._local_semantic_types[capture] = kind
                cursor, limit, direction = function.args[-3:]
                if not (collection or array or string or iterator_loop) and iterable.type != ASTType.RANGE_EXPRESSION:
                    valid = function.append_basic_block("valid_step")
                    invalid = function.append_basic_block("zero_step")
                    self._builder.cbranch(
                        self._builder.icmp_signed("==", direction, ir.Constant(integer, 0)), invalid, valid
                    )
                    self._builder.position_at_end(invalid)
                    trap = self.module.globals.get("llvm.trap") or ir.Function(
                        self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                    )
                    self._builder.call(trap, ())
                    self._builder.unreachable()
                    self._builder.position_at_end(valid)
                for local, value, kind in (
                    (request_key, function.args[0], NONE),
                    (environment_key, function.args[1], NONE),
                    (limit_key, limit, INT64 if integer.width == 64 else INT32),
                    (direction_key, direction, INT64 if integer.width == 64 else INT32),
                    (cursor_key, cursor, INT64 if integer.width == 64 else INT32),
                ):
                    slot = self._entry_alloca(value.type, local)
                    self._builder.store(value, slot)
                    self._locals[local] = slot
                    self._local_semantic_types[local] = kind
                environment = function.args[1] if handler_environment is not None else None
                self._cps_rebind_shared_captures(environment, shared_names)
                saved_names, saved_kinds = dict(self._locals), dict(self._local_semantic_types)
                iterator = statement.value[-1].value
                shadowed = {
                    item.value: f"{name}.outer.{item.value}" for item in statement.value if item.value in saved_names
                }
                body_managed = stage_managed
                for local, shadow_key in shadowed.items():
                    self._locals[shadow_key] = saved_names[local]
                    self._local_semantic_types[shadow_key] = saved_kinds[local]
                    if local in shared_names:
                        layout, fields = self._cps_shared_handler
                        fields = dict(fields)
                        fields[shadow_key] = fields[local]
                        self._cps_shared_handler = (layout, fields)
                    if local in body_managed:
                        body_managed = (body_managed - {local}) | {shadow_key}
                    if local in body_owned:
                        body_owned = (body_owned - {local}) | {shadow_key}
                if self._cps_owned_value_type(element_type):
                    body_owned = body_owned | {iterator}
                condition = function.append_basic_block("condition") if iterative else None
                if condition is not None:
                    self._builder.branch(condition)
                    self._builder.position_at_end(condition)
                    cursor = self._builder.load(self._locals[cursor_key])
                if collection or array or string:
                    collection_ptr = self._builder.load(self._locals[source_key if string else iterable.value])
                    if array:
                        length_value = ir.Constant(integer, iterable_type.length)
                    else:
                        kind = "list" if collection and iterable_type.name.startswith("list[") else "set"
                        length_name = "sigil_string_scalar_length" if string else f"sigil_{kind}_len"
                        length = self.module.globals.get(length_name) or ir.Function(
                            self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name=length_name
                        )
                        length_value = self._builder.call(length, (collection_ptr,))
                        if not string:
                            length_value = self._builder.trunc(length_value, integer)
                    within = self._builder.icmp_signed("<", cursor, length_value)
                elif not iterator_loop:
                    positive = self._builder.icmp_signed(">", direction, ir.Constant(integer, 0))
                    # The remaining iterable is a range, which has an inclusive slot.
                    inclusive = self._builder.load(self._locals[inclusive_key])  # type: ignore[index]
                    ascending = self._builder.select(
                        inclusive,
                        self._builder.icmp_signed("<=", cursor, limit),
                        self._builder.icmp_signed("<", cursor, limit),
                    )
                    descending = self._builder.select(
                        inclusive,
                        self._builder.icmp_signed(">=", cursor, limit),
                        self._builder.icmp_signed(">", cursor, limit),
                    )
                    within = self._builder.select(positive, ascending, descending)
                body = function.append_basic_block("body")
                done = function.append_basic_block("done")
                if iterator_loop:
                    iterator_ptr = self._builder.load(self._locals[iterable.value])
                    output = self._entry_alloca(ir.IntType(32), "iterator_value")
                    next_fn = self.module.globals.get("sigil_iterator_next") or ir.Function(
                        self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_iterator_next"
                    )
                    status = self._builder.call(next_fn, (iterator_ptr, self._builder.bitcast(output, pointer)))
                    remaining = function.append_basic_block("iterator_remaining")
                    failed = function.append_basic_block("iterator_failed")
                    self._builder.cbranch(
                        self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 1)), body, remaining
                    )
                    self._builder.position_at_end(remaining)
                    self._builder.cbranch(
                        self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 2)), failed, done
                    )
                    self._builder.position_at_end(failed)
                    error_fn = self.module.globals.get("sigil_pipeline_error") or ir.Function(
                        self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_pipeline_error"
                    )
                    error = self._builder.call(error_fn, (iterator_ptr,))
                    outcome_type = runner.function_type.return_type
                    payload_type = outcome_type.elements[1]
                    payload = ir.Constant(payload_type, None)
                    payload = self._builder.insert_value(payload, ir.Constant(ir.IntType(8), 0), 0)
                    payload = self._builder.insert_value(
                        payload, self._builder.bitcast(error, payload_type.elements[2]), 2
                    )
                    outcome = self._builder.insert_value(ir.Constant(outcome_type, None), payload, 1)
                    for local in stage_owned:
                        self._cps_clause_release(
                            self._builder.load(self._locals[local]), self._local_semantic_types[local]
                        )
                    if owns_frame:
                        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
                        )
                        self._builder.call(release, (function.args[0],))
                    self._builder.ret(outcome)
                else:
                    self._builder.cbranch(within, body, done)
                self._builder.position_at_end(body)
                if len(statement.value) == 2:
                    index_slot = self._entry_alloca(integer, statement.value[0].value)
                    self._builder.store(cursor, index_slot)
                    self._locals[statement.value[0].value] = index_slot
                    self._local_semantic_types[statement.value[0].value] = INT64 if string or iterator_loop else INT32
                iterator = statement.value[-1].value
                slot = self._entry_alloca(self._llvm_type(element_type), iterator)
                if iterator_loop:
                    self._builder.store(self._builder.load(output), slot)
                elif string:
                    self._emit_string_next_scalar(collection_ptr, self._locals[limit_key], slot)
                elif collection or array:
                    output_slot = slot
                    if array and element_type == BOOL:
                        output_slot = self._entry_alloca(ir.IntType(8), "loop_bool_element")
                    get_name = "sigil_array_get" if array else f"sigil_{kind}_get"
                    get = self.module.globals.get(get_name) or ir.Function(
                        self.module,
                        ir.FunctionType(ir.IntType(8), (pointer, ir.IntType(64), pointer)),
                        name=get_name,
                    )
                    index = self._builder.sext(cursor, ir.IntType(64))
                    found = self._builder.call(
                        get,
                        (collection_ptr, index, self._builder.bitcast(output_slot, pointer)),
                    )
                    if array:
                        self._trap_on_runtime_failure(found, "array_get")
                        if element_type == BOOL:
                            self._builder.store(
                                self._builder.trunc(self._builder.load(output_slot), ir.IntType(1)), slot
                            )
                else:
                    value = self._builder.trunc(cursor, slot.type.pointee) if element_type in {BYTE, INT8} else cursor
                    self._builder.store(value, slot)
                self._locals[iterator] = slot
                self._local_semantic_types[iterator] = element_type

                def next_iteration(current_managed, current_owned):
                    loop_captures = {capture for capture, _, _ in captures}
                    for local in current_owned - loop_captures:
                        kind = self._local_semantic_types[local]
                        self._release_typeops_value(self._builder.load(self._locals[local]), kind)
                    current_owned = current_owned & loop_captures
                    current_request = self._builder.load(self._locals[request_key])
                    current_environment = self._builder.load(self._locals[environment_key])
                    current_limit = self._builder.load(self._locals[limit_key])
                    current_direction = self._builder.load(self._locals[direction_key])
                    overflow_type = ir.LiteralStructType((integer, ir.IntType(1)))
                    name = f"llvm.sadd.with.overflow.i{integer.width}"
                    add = self.module.globals.get(name) or ir.Function(
                        self.module, ir.FunctionType(overflow_type, (integer, integer)), name=name
                    )
                    advanced = self._builder.call(
                        add, (self._builder.load(self._locals[cursor_key]), current_direction)
                    )
                    result_slot = self._entry_alloca(runner.function_type.return_type, "clause.loop.result")
                    exhausted = self._builder.function.append_basic_block("loop_overflow")
                    continuing = self._builder.function.append_basic_block("loop_continue")
                    merged = self._builder.function.append_basic_block("loop_merge")
                    self._builder.cbranch(self._builder.extract_value(advanced, 1), exhausted, continuing)
                    self._builder.position_at_end(exhausted)
                    current_slots = {
                        local: (self._locals[local], self._local_semantic_types[local]) for local in shadowed
                    }
                    previous_shared = self._cps_shared_handler
                    for local, shadow_key in shadowed.items():
                        self._locals[local] = self._locals[shadow_key]
                        self._local_semantic_types[local] = self._local_semantic_types[shadow_key]
                        if self._cps_shared_handler is not None and shadow_key in self._cps_shared_handler[1]:
                            layout, fields = self._cps_shared_handler
                            fields = dict(fields)
                            fields[local] = fields[shadow_key]
                            self._cps_shared_handler = (layout, fields)
                        if shadow_key in current_managed:
                            current_managed = (current_managed - {shadow_key}) | {local}
                        if shadow_key in current_owned:
                            current_owned = (current_owned - {shadow_key}) | {local}
                    if suffix_function is not None:
                        finished = finish_shared_suffix(current_request, current_environment, current_owned)
                    else:
                        finished = self._emit_cps_clause_stage(
                            suffix,
                            runner,
                            current_request,
                            layouts,
                            owns_request=False,
                            handler_environment=current_environment if environment is not None else None,
                            managed_names=current_managed,
                            owned_names=current_owned,
                        )
                    for local, (old_slot, old_kind) in current_slots.items():
                        self._locals[local] = old_slot
                        self._local_semantic_types[local] = old_kind
                    self._cps_shared_handler = previous_shared
                    self._builder.store(finished, result_slot)
                    self._builder.branch(merged)
                    self._builder.position_at_end(continuing)
                    capture_names = {shadowed.get(capture, capture) for capture, _, _ in captures}
                    for local in current_owned - capture_names:
                        self._cps_clause_release(
                            self._builder.load(self._locals[local]), self._local_semantic_types[local]
                        )
                    continued = self._builder.call(
                        borrowed,
                        (
                            current_request,
                            current_environment,
                            *(
                                self._builder.load(self._locals[shadowed.get(capture, capture)])
                                for capture, _, _ in captures
                            ),
                            self._builder.extract_value(advanced, 0),
                            current_limit,
                            current_direction,
                        ),
                    )
                    self._builder.store(continued, result_slot)
                    self._builder.branch(merged)
                    self._builder.position_at_end(merged)
                    return self._builder.load(result_slot)

                def break_loop(current_managed, current_owned):
                    if suffix_function is not None:
                        return finish_shared_suffix(
                            self._builder.load(self._locals[request_key]),
                            self._builder.load(self._locals[environment_key]),
                            current_owned,
                        )
                    current_slots = {
                        local: (self._locals[local], self._local_semantic_types[local]) for local in shadowed
                    }
                    previous_shared = self._cps_shared_handler
                    for local, shadow_key in shadowed.items():
                        self._locals[local] = self._locals[shadow_key]
                        self._local_semantic_types[local] = self._local_semantic_types[shadow_key]
                        if self._cps_shared_handler is not None and shadow_key in self._cps_shared_handler[1]:
                            layout, fields = self._cps_shared_handler
                            fields = dict(fields)
                            fields[local] = fields[shadow_key]
                            self._cps_shared_handler = (layout, fields)
                        if shadow_key in current_managed:
                            current_managed = (current_managed - {shadow_key}) | {local}
                        if shadow_key in current_owned:
                            current_owned = (current_owned - {shadow_key}) | {local}
                    try:
                        return self._emit_cps_clause_stage(
                            suffix,
                            runner,
                            self._builder.load(self._locals[request_key]),
                            layouts,
                            owns_request=False,
                            handler_environment=(
                                self._builder.load(self._locals[environment_key]) if environment is not None else None
                            ),
                            managed_names=current_managed,
                            owned_names=current_owned,
                        )
                    finally:
                        self._cps_shared_handler = previous_shared
                        for local, (old_slot, old_kind) in current_slots.items():
                            self._locals[local] = old_slot
                            self._local_semantic_types[local] = old_kind

                def finish_iterative(advance_loop, break_cleanup):
                    self._builder.position_at_end(break_cleanup)
                    if self._cps_owned_value_type(element_type):
                        self._release_managed(self._builder.load(slot), element_type)
                    self._builder.branch(done)
                    self._builder.position_at_end(advance_loop)
                    if self._cps_owned_value_type(element_type):
                        self._release_managed(self._builder.load(slot), element_type)
                    if inclusive_key is not None:
                        advance = function.append_basic_block("resume_advance")
                        self._builder.cbranch(
                            self._builder.and_(
                                self._builder.load(self._locals[inclusive_key]),
                                self._builder.icmp_signed(
                                    "==",
                                    self._builder.load(self._locals[cursor_key]),
                                    self._builder.load(self._locals[limit_key]),
                                ),
                            ),
                            done,
                            advance,
                        )
                        self._builder.position_at_end(advance)
                    add_name = f"llvm.sadd.with.overflow.i{integer.width}"
                    add = self.module.globals.get(add_name) or ir.Function(
                        self.module,
                        ir.FunctionType(ir.LiteralStructType((integer, ir.IntType(1))), (integer, integer)),
                        name=add_name,
                    )
                    advanced = self._builder.call(
                        add,
                        (self._builder.load(self._locals[cursor_key]), self._builder.load(self._locals[direction_key])),
                    )
                    following = self._builder.extract_value(advanced, 0)
                    next_block = function.append_basic_block("loop_advance_next")
                    self._builder.cbranch(self._builder.extract_value(advanced, 1), done, next_block)
                    self._builder.position_at_end(next_block)
                    self._builder.store(following, self._locals[cursor_key])
                    self._builder.branch(condition)

                if iterative and nested_resume:
                    advance_loop = function.append_basic_block("loop_advance")
                    break_cleanup = function.append_basic_block("loop_break_cleanup")

                    def resume(child):
                        return self._emit_cps_iterative_resume(child, runner, function.args[0], environment)

                    def pending(steps, routed, owned):
                        result = self._emit_cps_clause_stage(
                            steps,
                            runner,
                            function.args[0],
                            layouts,
                            owns_request=owns_frame,
                            handler_environment=environment,
                            managed_names=body_managed,
                            owned_names=body_owned | frozenset(owned),
                            on_fallthrough=next_iteration,
                            on_continue=next_iteration,
                            on_break=break_loop,
                            loop_keys=(request_key, environment_key),
                            precomputed_resume=routed,
                        )
                        self._builder.ret(result)

                    def suspend(steps, owned):
                        pending(steps, None, owned)

                    self._emit_cps_iterative_conditional_steps(
                        loop_body, advance_loop, break_cleanup, resume, pending, suspend
                    )
                    finish_iterative(advance_loop, break_cleanup)
                elif iterative:
                    advance_loop = function.append_basic_block("loop_advance")
                    break_cleanup = function.append_basic_block("loop_break_cleanup")
                    for index, child in enumerate(loop_body):
                        if (
                            child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                            and self._cps_clause_loop_resume(child) is None
                        ):
                            call = child.children[0]
                            call_step = self._emit_expression(call)
                            completed = function.append_basic_block("call_completed")
                            pending_call = function.append_basic_block("call_pending")
                            self._builder.cbranch(
                                self._builder.icmp_unsigned(
                                    "==", self._builder.extract_value(call_step, 0), ir.Constant(ir.IntType(8), 0)
                                ),
                                completed,
                                pending_call,
                            )
                            self._builder.position_at_end(pending_call)
                            result = self._emit_cps_clause_call_stage(
                                child,
                                loop_body[index + 1 :],
                                runner,
                                function.args[0],
                                layouts,
                                owns_request=owns_frame,
                                handler_environment=environment,
                                managed_names=body_managed,
                                owned_names=body_owned,
                                on_fallthrough=next_iteration,
                                on_break=break_loop,
                                loop_keys=(request_key, environment_key),
                                precomputed_step=call_step,
                            )
                            self._builder.ret(result)
                            self._builder.position_at_end(completed)
                            result_value = self._builder.extract_value(call_step, 1)
                            destination = self._node_semantic_type(child)
                            if result_value.type != self._llvm_type(destination):
                                result_value = self._coerce_option_payload(
                                    result_value, destination, source_type=self._node_semantic_type(call)
                                )
                            result_slot = self._entry_alloca(result_value.type, child.value.name)
                            self._builder.store(result_value, result_slot)
                            self._locals[child.value.name] = result_slot
                            self._local_semantic_types[child.value.name] = destination
                            continue
                        if child.type == ASTType.ASSIGNMENT_EXPRESSION:
                            self._emit_assignment(child)
                            continue
                        if child.type == ASTType.CALL_EXPRESSION:
                            self._emit_expression(child)
                            continue
                        if child.type in {
                            ASTType.BREAK_STATEMENT,
                            ASTType.CONTINUE_STATEMENT,
                            ASTType.CONDITIONAL_STATEMENT,
                        }:
                            self._emit_cps_iterative_loop_control(child, break_cleanup, advance_loop)
                            if self._builder.block.is_terminated:
                                break
                            continue
                        routed = self._emit_cps_iterative_resume(
                            self._cps_clause_loop_resume(child), runner, function.args[0], environment
                        )
                        completed = function.append_basic_block("resume_completed")
                        pending = function.append_basic_block("resume_pending")
                        self._builder.cbranch(
                            self._builder.icmp_unsigned(
                                "==", self._builder.extract_value(routed, 0), ir.Constant(ir.IntType(8), 0)
                            ),
                            completed,
                            pending,
                        )
                        self._builder.position_at_end(pending)
                        result = self._emit_cps_clause_stage(
                            loop_body[index:],
                            runner,
                            function.args[0],
                            layouts,
                            owns_request=owns_frame,
                            handler_environment=environment,
                            managed_names=body_managed,
                            owned_names=body_owned,
                            on_fallthrough=next_iteration,
                            on_continue=next_iteration,
                            on_break=break_loop,
                            loop_keys=(request_key, environment_key),
                            precomputed_resume=routed,
                        )
                        self._builder.ret(result)
                        self._builder.position_at_end(completed)
                        self._cps_bind_iterative_resume(child, routed)
                    if not self._builder.block.is_terminated:
                        self._builder.branch(advance_loop)
                    finish_iterative(advance_loop, break_cleanup)
                else:
                    result = self._emit_cps_clause_stage(
                        loop_body,
                        runner,
                        function.args[0],
                        layouts,
                        owns_request=owns_frame,
                        handler_environment=environment,
                        managed_names=body_managed,
                        owned_names=body_owned,
                        on_fallthrough=next_iteration,
                        on_continue=next_iteration,
                        on_break=break_loop,
                        loop_keys=(request_key, environment_key),
                    )
                    self._builder.ret(result)
                self._builder.position_at_end(done)
                self._locals, self._local_semantic_types = saved_names, saved_kinds
                if suffix_function is not None:
                    result = finish_shared_suffix(function.args[0], function.args[1], stage_owned if owns_frame else ())
                    if owns_frame:
                        _, release, _ = self._cps_clause_runtime()
                        self._builder.call(release, (function.args[0],))
                else:
                    result = self._emit_cps_clause_stage(
                        suffix,
                        runner,
                        function.args[0],
                        layouts,
                        owns_request=owns_frame,
                        handler_environment=environment,
                        managed_names=stage_managed,
                        owned_names=stage_owned,
                    )
                self._builder.ret(result)
        finally:
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._cps_shared_handler = saved_shared_handler
        result = self._builder.call(
            owned if owns_request else borrowed,
            (
                request,
                handler_environment or ir.Constant(pointer, None),
                *(value for _, value, _ in captures),
                start,
                stop,
                step,
            ),
        )
        if not owns_request:
            for local in owned_names:
                self._cps_clause_release(self._builder.load(self._locals[local]), self._local_semantic_types[local])
        if string:
            self._release_managed(source, STRING)
            self._locals.pop(source_key)
            self._local_semantic_types.pop(source_key)
        if inclusive_key is not None:
            self._locals.pop(inclusive_key)
            self._local_semantic_types.pop(inclusive_key)
        return result
